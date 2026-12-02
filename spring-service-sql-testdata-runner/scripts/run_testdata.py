#!/usr/bin/env python3
"""
spring-service-sql-testdata-runner

Execute the SQL produced by spring-service-sql-testdata-generator (testdata/) against an
Oracle database (local / QA only) and write an execution-result markdown report.

Modes:
  --mode dry-run       no DB connection: resolve config, production check, static safety
                       check, split statements, print the plan (+ --init-expectations)
  --mode execute       cleanup.sql -> insert-*.sql -> verification.sql, write result md
  --mode cleanup-only  cleanup.sql only, write result md

Drivers:
  python  python-oracledb (thin mode, no Oracle Client needed)
  java    scripts/RunTestdataExecutor.java + ojdbc11.jar (fallback)
  auto    python if `import oracledb` works, else java

Exit codes: 0 PASS / 1 FAIL / 2 REFUSED (production target or safety violation) / 3 usage or config error
"""
import argparse
import base64
import datetime as dt
import decimal
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except Exception:
        pass

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_DIR = SCRIPT_DIR.parent
PROD_KEYWORDS = ("prod", "prd", "production", "live")
DEFAULT_PASSWORD_ENV = "TESTDATA_DB_PASSWORD"
INTERNAL_PASSWORD_ENV = "TESTDATA_RUNNER_INTERNAL_PASSWORD"
MAX_CELL = 100
OJDBC_ARTIFACT = "com.oracle.database.jdbc:ojdbc11:23.6.0.24.10"
EXIT_PASS, EXIT_FAIL, EXIT_REFUSED, EXIT_CONFIG = 0, 1, 2, 3

BANNED_KEYWORDS = ["TRUNCATE", "DROP", "ALTER", "UPDATE", "MERGE", "CREATE", "RENAME",
                   "GRANT", "REVOKE", "FLASHBACK", "PURGE", "LOCK"]
BANNED_PATTERNS = [(r"\bEXECUTE\s+IMMEDIATE\b", "EXECUTE IMMEDIATE"),
                   (r"\bDBMS_SQL\b", "DBMS_SQL"),
                   (r"\bCOMMIT\b", "COMMIT（PL/SQL 內）"),
                   (r"\bROLLBACK\b", "ROLLBACK（PL/SQL 內）")]
WRITE_FILE_KINDS = {"INSERT", "DELETE", "SELECT", "WITH", "PLSQL"}
READ_FILE_KINDS = {"SELECT", "WITH"}
TX_CONTROL = {"COMMIT", "ROLLBACK", "SAVEPOINT"}
SQLPLUS_CMDS = {"SET", "PROMPT", "SPOOL", "WHENEVER", "REM", "REMARK", "EXIT", "QUIT",
                "SHOW", "DEFINE", "UNDEFINE", "COLUMN", "TTITLE", "BTITLE", "BREAK", "CLEAR"}


class ConfigError(Exception):
    pass


# --------------------------------------------------------------------------------------
# SQL lexing / splitting
# --------------------------------------------------------------------------------------

def scan_sql(text):
    """Return (masked, nocomment, literals).

    masked:    same length as text; comments and the *content* of quoted strings/identifiers
               replaced by spaces (quotes and newlines kept) -> safe for keyword search.
    nocomment: same length; only comments replaced by spaces.
    literals:  [(start, end, value)] of single-quoted string literals (start/end = quote pos).
    """
    n = len(text)
    masked = list(text)
    nocomment = list(text)
    literals = []
    closing = {"[": "]", "{": "}", "(": ")", "<": ">"}
    i = 0
    while i < n:
        c = text[i]
        if c == "-" and text.startswith("--", i):
            j = text.find("\n", i)
            j = n if j < 0 else j
            for k in range(i, j):
                masked[k] = nocomment[k] = " "
            i = j
        elif c == "/" and text.startswith("/*", i):
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            for k in range(i, j):
                if text[k] != "\n":
                    masked[k] = nocomment[k] = " "
            i = j
        elif c == "'" and i > 0 and text[i - 1] in "qQ" and (i < 2 or not (text[i - 2].isalnum() or text[i - 2] == "_")) and i + 1 < n:
            # Oracle alternative quoting: q'[ ... ]'
            delim = text[i + 1]
            close = closing.get(delim, delim) + "'"
            j = text.find(close, i + 2)
            j = n - 1 if j < 0 else j + 1
            for k in range(i + 1, j):
                if text[k] != "\n":
                    masked[k] = " "
            literals.append((i, j, text[i + 2:j - 1]))
            i = j + 1
        elif c in ("'", '"'):
            j = i + 1
            while j < n:
                if text[j] == c:
                    if j + 1 < n and text[j + 1] == c:
                        j += 2
                        continue
                    break
                j += 1
            for k in range(i + 1, min(j, n)):
                if text[k] != "\n":
                    masked[k] = " "
            if c == "'":
                literals.append((i, min(j, n - 1), text[i + 1:j].replace("''", "'")))
            i = j + 1
        else:
            i += 1
    return "".join(masked), "".join(nocomment), literals


def line_of(text, pos):
    return text.count("\n", 0, pos) + 1


def first_word(s):
    m = re.match(r"\s*([A-Za-z_@]+)", s)
    return m.group(1).upper() if m else ""


def split_statements(text, filename):
    """Split a SQL file into statements.

    - normal statements end with ';' outside strings/comments (the ';' is not sent)
    - PL/SQL blocks (BEGIN/DECLARE/CREATE ... PROCEDURE...) end with a line holding only '/'
    - SQL*Plus commands (SET, PROMPT, ...) are one line, kind SQLPLUS (ignored at execution)
    """
    masked, nocomment, literals = scan_sql(text)
    n = len(text)
    stmts = []
    pos = 0
    slash_line = re.compile(r"^[ \t]*/[ \t]*$", re.M)
    while pos < n:
        m = re.compile(r"\S").search(masked, pos)
        if not m:
            break
        start = m.start()
        # standalone '/' line (SQL*Plus re-run) -> skip
        line_end = masked.find("\n", start)
        line_end = n if line_end < 0 else line_end
        if masked[start:line_end].strip() == "/":
            pos = line_end + 1
            continue
        word = first_word(masked[start:start + 40])
        rest_head = masked[start:start + 200].upper()
        is_block = word in ("BEGIN", "DECLARE") or (
            word == "CREATE" and re.match(r"\s*CREATE\s+(OR\s+REPLACE\s+)?(EDITIONABLE\s+|NONEDITIONABLE\s+)?(PROCEDURE|FUNCTION|PACKAGE|TRIGGER|TYPE)\b", rest_head))
        if word in SQLPLUS_CMDS or word.startswith("@"):
            end = line_end
            kind = "SQLPLUS"
            nxt = line_end + 1
        elif is_block:
            sm = slash_line.search(masked, start)
            if sm:
                end, nxt = sm.start(), sm.end() + 1
            else:
                end, nxt = n, n
            kind = "PLSQL" if word != "CREATE" else "CREATE"
        else:
            semi = masked.find(";", start)
            if semi < 0:
                end, nxt = n, n
            else:
                end, nxt = semi, semi + 1
            kind = word or "UNKNOWN"
        sql = text[start:end].rstrip()
        # trim trailing comments/whitespace that belong to nothing
        while sql and masked[start + len(sql) - 1] == " " and not text[start + len(sql) - 1].isspace():
            sql = sql[:-1].rstrip()
        if kind == "PLSQL" or kind == "CREATE":
            sql = text[start:end].rstrip()
        if sql.strip():
            stmts.append({
                "file": filename,
                "index": len(stmts) + 1,
                "line": line_of(text, start),
                "start": start,
                "end": start + len(sql),
                "sql": sql,
                "kind": kind,
            })
        pos = max(nxt, start + 1)
    return stmts, masked, nocomment, literals


def sql_hash(nocomment_sql):
    norm = re.sub(r"\s+", " ", nocomment_sql).strip()
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:12]


def preview(sql, width=80):
    s = re.sub(r"\s+", " ", sql).strip()
    return s if len(s) <= width else s[:width - 1] + "…"


# --------------------------------------------------------------------------------------
# Static safety check
# --------------------------------------------------------------------------------------

def detect_prefix(readme_text):
    if not readme_text:
        return "TEST_", "預設（README 未找到可用 prefix）"
    tokens = re.findall(r"(?<![A-Za-z0-9_])TEST_[A-Z0-9]+_[A-Z0-9_%]*", readme_text)
    prefixes = [re.match(r"TEST_[A-Z0-9]+_", t).group(0) for t in tokens]
    if not prefixes:
        return "TEST_", "預設（README 未找到可用 prefix）"
    counts = Counter(prefixes)
    best = max(counts.items(), key=lambda kv: (kv[1], -prefixes.index(kv[0])))[0]
    return best, f"README（出現 {counts[best]} 次）"


def check_file(fileinfo, prefix):
    """Append violations/warnings to fileinfo; mark statements to ignore."""
    text = fileinfo["text"]
    masked = fileinfo["masked"]
    nocomment = fileinfo["nocomment"]
    literals = fileinfo["literals"]
    role = fileinfo["role"]
    violations = fileinfo.setdefault("violations", [])
    warnings = fileinfo.setdefault("warnings", [])
    allowed = READ_FILE_KINDS if role == "verification" else WRITE_FILE_KINDS

    for st in fileinfo["statements"]:
        s, e = st["start"], st["end"]
        mseg = masked[s:e]
        st["hash"] = sql_hash(nocomment[s:e])
        st["ignored"] = None
        kind = st["kind"]

        if kind == "SQLPLUS":
            st["ignored"] = "SQL*Plus 指令，runner 不執行"
            warnings.append((st["line"], f"已忽略 SQL*Plus 指令：{preview(st['sql'], 40)}"))
            continue
        if kind in TX_CONTROL and kind != "SAVEPOINT" and re.fullmatch(r"\s*(COMMIT|ROLLBACK)(\s+WORK)?\s*", mseg, re.I):
            st["ignored"] = "交易由 runner 控制，忽略檔案內的 COMMIT/ROLLBACK"
            warnings.append((st["line"], f"已忽略 {kind}（交易由 runner 以檔案為單位控制）"))
            continue

        if kind not in allowed:
            if role == "verification":
                violations.append((st["line"], f"verification.sql 只允許 SELECT/WITH，發現 {kind}"))
            else:
                violations.append((st["line"], f"不允許的語句類型：{kind}"))

        for kw in BANNED_KEYWORDS:
            for m in re.finditer(r"\b%s\b" % kw, mseg, re.I):
                violations.append((line_of(text, s + m.start()), f"禁止的關鍵字：{kw}"))
        for pat, label in BANNED_PATTERNS:
            if label.startswith(("COMMIT", "ROLLBACK")) and kind != "PLSQL":
                continue
            for m in re.finditer(pat, mseg, re.I):
                violations.append((line_of(text, s + m.start()), f"禁止的語法：{label}"))

        # DELETE must have WHERE and every OR-branch must hold a prefix literal
        for m in re.finditer(r"\bDELETE\b", mseg, re.I):
            ds = s + m.start()
            semi = masked.find(";", ds, e)
            de = e if semi < 0 else semi
            clause = masked[ds:de]
            wm = re.search(r"\bWHERE\b", clause, re.I)
            dline = line_of(text, ds)
            if not wm:
                violations.append((dline, "DELETE 沒有 WHERE 條件"))
                continue
            ws = ds + wm.end()
            branches = []
            last = ws
            for om in re.finditer(r"\bOR\b", masked[ws:de], re.I):
                branches.append((last, ws + om.start()))
                last = ws + om.end()
            branches.append((last, de))
            for bs, be in branches:
                ok = any(bs <= ls < be and lv.upper().startswith(prefix.upper()) for ls, _, lv in literals)
                if not ok:
                    violations.append((dline, f"DELETE 的 WHERE 條件（或其中一個 OR 分支）未包含以 '{prefix}' 開頭的測試 prefix"))
                    break

        # Oracle compatibility warnings (never block, never rewrite)
        for vm in re.finditer(r"\bVALUES\s*\(", mseg, re.I):
            depth, k = 0, vm.end() - 1
            while k < len(mseg):
                if mseg[k] == "(":
                    depth += 1
                elif mseg[k] == ")":
                    depth -= 1
                    if depth == 0:
                        break
                k += 1
            if re.match(r"\s*,\s*\(", mseg[k + 1:]):
                warnings.append((line_of(text, s + vm.start()), "多列 VALUES (...),(...) 在 Oracle 23ai 之前不支援"))
        for pat, msg in [(r"\bLIMIT\s+\d", "LIMIT 不是 Oracle 語法（請用 FETCH FIRST n ROWS ONLY）"),
                         (r"\bNOW\s*\(", "NOW() 不是 Oracle 函式（請用 SYSDATE / SYSTIMESTAMP）"),
                         (r"`", "反引號識別字不是 Oracle 語法"),
                         (r"::", "PostgreSQL 型別轉換 :: 不是 Oracle 語法"),
                         (r"\bILIKE\b", "ILIKE 不是 Oracle 語法"),
                         (r"\bAUTO_INCREMENT\b", "AUTO_INCREMENT 不是 Oracle 語法"),
                         (r"\bON\s+CONFLICT\b", "ON CONFLICT 不是 Oracle 語法"),
                         (r"\b(TRUE|FALSE)\b", "BOOLEAN 字面值在 Oracle 23ai 之前的 SQL 不支援")]:
            for wm2 in re.finditer(pat, mseg, re.I):
                warnings.append((line_of(text, s + wm2.start()), msg))
        for ls, le, lv in literals:
            if s <= ls < e and re.fullmatch(r"\d{4}-\d{2}-\d{2}([ T]\d{2}:\d{2}(:\d{2}(\.\d+)?)?)?", lv):
                before = masked[max(0, ls - 40):ls]
                if not re.search(r"(\bDATE|\bTIMESTAMP|\bTO_DATE\s*\(|\bTO_TIMESTAMP\s*\(|\bTO_CHAR\s*\()\s*$", before, re.I):
                    warnings.append((line_of(text, ls), f"日期字串 '{lv}' 未使用 DATE/TIMESTAMP 字面值或 TO_DATE，結果依賴 NLS_DATE_FORMAT"))


# --------------------------------------------------------------------------------------
# Spring config resolution
# --------------------------------------------------------------------------------------

def _unquote(v):
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        return v[1:-1]
    return v


def _strip_yaml_comment(line):
    out, q = [], None
    for i, ch in enumerate(line):
        if q:
            if ch == q:
                q = None
        elif ch in "\"'":
            q = ch
        elif ch == "#" and (i == 0 or line[i - 1] in " \t"):
            break
        out.append(ch)
    return "".join(out).rstrip()


def parse_yaml_docs(text):
    docs, cur, stack = [], {}, []
    for raw in text.splitlines():
        if raw.strip() == "---":
            docs.append(cur)
            cur, stack = {}, []
            continue
        line = _strip_yaml_comment(raw)
        if not line.strip() or line.lstrip().startswith("-"):
            continue
        indent = len(line) - len(line.lstrip())
        m = re.match(r"\s*([^:]+?)\s*:(?:\s+(.*)|\s*)$", line)
        if not m:
            continue
        key, val = _unquote(m.group(1)), m.group(2)
        while stack and stack[-1][0] >= indent:
            stack.pop()
        full = ".".join([k for _, k in stack] + [key])
        if val is None or val.strip() == "" or val.strip() in ("|", ">"):
            stack.append((indent, key))
        else:
            cur[norm_key(full)] = _unquote(val)
    docs.append(cur)
    return docs


def parse_properties(text):
    d = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line[0] in "#!":
            continue
        m = re.match(r"([^=:\s]+)\s*[=:]\s*(.*)$", line)
        if m:
            d[norm_key(m.group(1))] = m.group(2).strip()
    return [d]


def norm_key(k):
    return k.strip().lower().replace("-", "")


def load_config_file(path, profile):
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    docs = parse_properties(text) if str(path).endswith(".properties") else parse_yaml_docs(text)
    merged = {}
    for d in docs:
        act = d.get("spring.config.activate.onprofile") or d.get("spring.profiles")
        if act and profile not in [p.strip() for p in re.split(r"[,|&!]", act)]:
            continue
        merged.update(d)
    return merged


def find_config(project_root, profile, config_file):
    if config_file:
        p = Path(config_file)
        if not p.is_file():
            raise ConfigError(f"找不到設定檔：{config_file}")
        files = []
        base_dir = p.parent
        for name in ("application.yml", "application.yaml", "application.properties"):
            if (base_dir / name).is_file() and (base_dir / name) != p:
                files.append(base_dir / name)
        files.append(p)
        return files
    if not profile:
        return []
    root = Path(project_root)
    cands = []
    for ext in ("yml", "yaml", "properties"):
        cands += [c for c in root.glob(f"**/src/main/resources/application-{profile}.{ext}")
                  if not any(part in ("target", "build", "node_modules", ".git") for part in c.parts)]
    if not cands:
        raise ConfigError(f"在 {root} 下找不到 src/main/resources/application-{profile}.yml/yaml/properties；請改用 --config-file 或 --url/--user")
    dirs = sorted({c.parent for c in cands})
    if len(dirs) > 1:
        raise ConfigError("找到多個模組的設定檔，請用 --config-file 指定：\n  " + "\n  ".join(str(c) for c in cands))
    d = dirs[0]
    files = []
    for name in ("application.yml", "application.yaml", "application.properties"):
        if (d / name).is_file():
            files.append(d / name)
    files += sorted(cands)
    return files


def resolve_placeholders(value, props, depth=0):
    """Resolve ${NAME:default}. Returns (value, unresolved: bool)."""
    if value is None:
        return None, True
    unresolved = False

    def repl(m):
        nonlocal unresolved
        inner = m.group(1)
        name, _, default = inner.partition(":")
        has_default = ":" in inner
        for cand in (name, name.upper().replace(".", "_").replace("-", "_")):
            if cand in os.environ:
                return os.environ[cand]
        if norm_key(name) in props and depth < 5:
            v, u = resolve_placeholders(props[norm_key(name)], props, depth + 1)
            if not u:
                return v
        if has_default:
            return default
        unresolved = True
        return m.group(0)

    out = re.sub(r"\$\{([^{}]+)\}", repl, value)
    if re.match(r"^ENC\(.*\)$", out.strip()):
        unresolved = True
    return out, unresolved


def resolve_connection(args):
    info = {"config_files": [], "url": None, "user": None, "schema": None, "password": None,
            "password_source": None, "notes": []}
    props = {}
    files = find_config(args.project_root, args.profile, args.config_file)
    for f in files:
        props.update(load_config_file(f, args.profile or ""))
    info["config_files"] = [str(f) for f in files]

    def pick(*keys):
        for k in keys:
            if norm_key(k) in props:
                v, unresolved = resolve_placeholders(props[norm_key(k)], props)
                return v, unresolved, k
        return None, False, None

    url, url_unres, _ = pick("spring.datasource.url", "spring.datasource.hikari.jdbc-url", "spring.datasource.jdbc-url")
    user, user_unres, _ = pick("spring.datasource.username", "spring.datasource.hikari.username")
    pwd, pwd_unres, _ = pick("spring.datasource.password", "spring.datasource.hikari.password")
    schema, schema_unres, schema_key = pick("spring.jpa.properties.hibernate.default_schema",
                                            "spring.jpa.properties.hibernate.defaultschema",
                                            "spring.datasource.hikari.schema")

    if args.url:
        info["url"] = args.url
    elif url and not url_unres:
        info["url"] = url
    elif url:
        info["notes"].append(f"設定檔中的 URL 含無法解析的佔位符：{url}")
    if args.user:
        info["user"] = args.user
    elif user and not user_unres:
        info["user"] = user
    elif user:
        info["notes"].append(f"設定檔中的 username 含無法解析的佔位符：{user}")

    if args.schema:
        info["schema"] = args.schema
    elif schema and not schema_unres:
        info["schema"] = schema
        info["notes"].append(f"schema 取自 {schema_key}")
    if info["schema"] and not re.fullmatch(r"[A-Za-z][A-Za-z0-9_$#]{0,127}", info["schema"]):
        raise ConfigError(f"schema 名稱不合法：{info['schema']}")

    env_name = args.password_env or DEFAULT_PASSWORD_ENV
    if os.environ.get(env_name):
        info["password"], info["password_source"] = os.environ[env_name], f"環境變數 {env_name}"
    elif pwd and not pwd_unres:
        info["password"], info["password_source"] = pwd, "設定檔"
    else:
        info["password_source"] = f"未取得（請設定環境變數 {env_name}）"

    if info["url"]:
        # never keep credentials embedded in the URL (jdbc:oracle:thin:user/pass@host)
        cleaned = re.sub(r"(?i)(jdbc:oracle:thin:)[^@]*@", r"\1@", info["url"])
        if cleaned != info["url"]:
            info["notes"].append("URL 內嵌的帳密已移除，請改用 username / 密碼環境變數")
            info["url"] = cleaned
        info.update(parse_jdbc_url(info["url"]))
    return info


def parse_jdbc_url(url):
    m = re.match(r"(?i)jdbc:oracle:thin:@(.*)$", url.strip())
    rest = m.group(1) if m else url.strip()
    if rest.startswith("("):
        host = re.search(r"(?i)HOST\s*=\s*([^)\s]+)", rest)
        port = re.search(r"(?i)PORT\s*=\s*(\d+)", rest)
        svc = re.search(r"(?i)(SERVICE_NAME|SID)\s*=\s*([^)\s]+)", rest)
        return {"dsn": rest, "host": host.group(1) if host else "?", "port": port.group(1) if port else "?",
                "service": svc.group(2) if svc else "?", "sid": None,
                "display": f"{host.group(1) if host else '?'}:{port.group(1) if port else '?'}/{svc.group(2) if svc else '?'}"}
    rest = rest.split("?")[0]
    rest = re.sub(r"^//", "", rest)
    m2 = re.match(r"([^:/]+)(?::(\d+))?([:/])(.+)$", rest)
    if m2:
        host, port, sep, name = m2.group(1), m2.group(2) or "1521", m2.group(3), m2.group(4)
        if sep == ":":
            return {"dsn": None, "host": host, "port": port, "service": None, "sid": name,
                    "display": f"{host}:{port}:{name} (SID)"}
        return {"dsn": f"{host}:{port}/{name}", "host": host, "port": port, "service": name, "sid": None,
                "display": f"{host}:{port}/{name}"}
    return {"dsn": rest, "host": rest, "port": "", "service": rest, "sid": None, "display": f"{rest} (TNS alias)"}


def production_hits(conn, profile):
    hits = []
    targets = {"URL": conn.get("url") or "", "profile": profile or "",
               "設定檔": " ".join(Path(f).name for f in conn.get("config_files", []))}
    for label, val in targets.items():
        low = val.lower()
        for kw in PROD_KEYWORDS:
            if kw in low:
                hits.append(f"{label} 含 '{kw}'：{val}")
    return hits


# --------------------------------------------------------------------------------------
# Test data directory
# --------------------------------------------------------------------------------------

def load_testdata(args):
    d = Path(args.dir)
    if not d.is_dir():
        raise ConfigError(f"找不到測試資料目錄：{d}")
    readme = d / "README.md"
    readme_text = readme.read_text(encoding="utf-8", errors="replace") if readme.is_file() else ""
    all_sql = sorted(p.name for p in d.glob("*.sql"))
    inserts = [n for n in all_sql if n.lower().startswith("insert-")]

    # order inserts: README order first, then normal case, then alphabetical
    readme_order = []
    for m in re.finditer(r"insert-[A-Za-z0-9_.-]+?\.sql", readme_text):
        if m.group(0) in inserts and m.group(0) not in readme_order:
            readme_order.append(m.group(0))
    rest = sorted([n for n in inserts if n not in readme_order], key=lambda n: (0 if "normal" in n.lower() else 1, n))
    inserts = readme_order + rest

    if args.scenarios:
        wanted = []
        for s in [x.strip() for x in args.scenarios.split(",") if x.strip()]:
            name = s if s.lower().endswith(".sql") else s + ".sql"
            name = name if name.lower().startswith("insert-") else "insert-" + name
            if name not in inserts:
                raise ConfigError(f"找不到 scenario 檔：{name}（可用：{', '.join(inserts) or '無'}）")
            wanted.append(name)
        selected_inserts = [n for n in inserts if n in wanted]
    else:
        selected_inserts = inserts

    plan = []
    if "cleanup.sql" in all_sql:
        plan.append(("cleanup.sql", "cleanup"))
    elif args.mode == "cleanup-only":
        raise ConfigError("cleanup-only 模式需要 cleanup.sql，但目錄中沒有")
    if args.mode != "cleanup-only":
        plan += [(n, "insert") for n in selected_inserts]
        if "verification.sql" in all_sql:
            plan.append(("verification.sql", "verification"))

    planned = {n for n, _ in plan}
    not_selected = [n for n in all_sql if n not in planned]

    files = []
    for name, role in plan:
        text = (d / name).read_text(encoding="utf-8-sig", errors="replace")
        stmts, masked, nocomment, literals = split_statements(text, name)
        files.append({"name": name, "role": role, "text": text, "statements": stmts,
                      "masked": masked, "nocomment": nocomment, "literals": literals,
                      "mode": "each" if role == "verification" else "tx"})
    service = None
    m = re.search(r"^#\s+(.+)$", readme_text, re.M)
    if m:
        service = m.group(1).strip()
    readme_mentions = []
    for m in re.finditer(r"insert-[A-Za-z0-9_.-]+?\.sql", readme_text):
        if m.group(0) not in readme_mentions:
            readme_mentions.append(m.group(0))
    return {"dir": d, "readme_text": readme_text, "readme_exists": readme.is_file(), "files": files,
            "all_sql": all_sql, "inserts": inserts, "selected_inserts": selected_inserts,
            "not_selected": not_selected, "service": service, "readme_mentions": readme_mentions}


# --------------------------------------------------------------------------------------
# Expectations
# --------------------------------------------------------------------------------------

def _yaml_scalar(v):
    v = v.strip()
    if v.startswith('"'):
        try:
            return json.loads(v)
        except Exception:
            return v.strip('"')
    return _unquote(v)


def load_expectations(path):
    items = []
    cur = None
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        m = re.match(r"\s*-\s+(\w+)\s*:\s*(.*)$", raw)
        if m:
            cur = {m.group(1): _yaml_scalar(m.group(2))}
            items.append(cur)
            continue
        m = re.match(r"\s+(\w+)\s*:\s*(.*)$", raw)
        if m and cur is not None:
            cur[m.group(1)] = _yaml_scalar(m.group(2))
    return items


def write_expectation_skeleton(path, verif):
    lines = [
        "# expectations for verification.sql (spring-service-sql-testdata-runner)",
        "# expect 語法：rows=N | rows>=N | rows>N | rows<=N | rows<N | rows!=N | INFO",
        "# sql_hash 對不上（SQL 已修改）時，該查詢會降為 INFO。",
        "version: 1",
        "file: verification.sql",
        "queries:",
    ]
    for st in verif["statements"]:
        if st.get("ignored"):
            continue
        lines += [
            f"  - index: {st['index']}",
            f"    line: {st['line']}",
            f"    sql_hash: {json.dumps(st['hash'])}",
            f"    sql_preview: {json.dumps(preview(st['sql'], 100), ensure_ascii=False)}",
            '    expect: "TODO"',
            '    reason: ""',
        ]
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def match_expectations(verif, exp_items):
    """Attach expectation to each verification statement. Returns list of notes."""
    notes = []
    by_hash = {}
    for it in exp_items:
        by_hash.setdefault(str(it.get("sql_hash", "")), []).append(it)
    used = set()
    for st in verif["statements"]:
        cands = by_hash.get(st["hash"], [])
        chosen = None
        for it in cands:
            if str(it.get("index")) == str(st["index"]) and id(it) not in used:
                chosen = it
        if not chosen:
            chosen = next((it for it in cands if id(it) not in used), None)
        if chosen:
            used.add(id(chosen))
            st["expect"] = str(chosen.get("expect", "")).strip()
            st["reason"] = str(chosen.get("reason", "")).strip()
        else:
            st["expect"] = None
            stale = [it for it in exp_items if str(it.get("index")) == str(st["index"])]
            st["expect_note"] = "SQL 已變更（hash 不符），降為 INFO" if stale else "無對應 expectation"
    orphan = [it for it in exp_items if id(it) not in used]
    for it in orphan:
        notes.append(f"expectation index={it.get('index')} line={it.get('line')} 找不到對應的查詢（hash {it.get('sql_hash')}）")
    return notes


def evaluate(expect, total):
    if not expect or expect.upper() in ("INFO", "TODO"):
        return "INFO"
    m = re.fullmatch(r"rows\s*(==|=|>=|<=|!=|>|<)\s*(\d+)", expect.strip(), re.I)
    if not m:
        return "INFO"
    op, n = m.group(1), int(m.group(2))
    ok = {"=": total == n, "==": total == n, ">=": total >= n, "<=": total <= n,
          "!=": total != n, ">": total > n, "<": total < n}[op]
    return "PASS" if ok else "FAIL"


# --------------------------------------------------------------------------------------
# Execution backends
# --------------------------------------------------------------------------------------

def fmt_value(v):
    if v is None:
        return None
    if isinstance(v, dt.datetime):
        s = v.strftime("%Y-%m-%dT%H:%M:%S")
        return s + (".%06d" % v.microsecond if v.microsecond else "")
    if isinstance(v, dt.date):
        return v.strftime("%Y-%m-%dT00:00:00")
    if isinstance(v, decimal.Decimal):
        if v == v.to_integral_value():
            return str(v.quantize(decimal.Decimal(1)))
        return format(v.normalize(), "f")
    if isinstance(v, (bytes, bytearray)):
        return f"<BINARY {len(v)} bytes>"
    if isinstance(v, dt.timedelta):
        return str(v)
    s = str(v)
    return s[:1000]


def build_exec_plan(td):
    plan = []
    for f in td["files"]:
        plan.append({"name": f["name"], "mode": f["mode"],
                     "statements": [{"index": st["index"], "sql": st["sql"]}
                                    for st in f["statements"] if not st.get("ignored")]})
    return plan


def run_python_backend(conn, plan, max_rows):
    import oracledb
    oracledb.defaults.fetch_lobs = False
    oracledb.defaults.fetch_decimals = True
    out = {"driver": f"python-oracledb {oracledb.__version__} (thin)", "connect_error": None, "files": []}
    try:
        if conn.get("sid"):
            dsn = oracledb.makedsn(conn["host"], int(conn["port"]), sid=conn["sid"])
        else:
            dsn = conn["dsn"]
        c = oracledb.connect(user=conn["user"], password=conn["password"], dsn=dsn)
    except Exception as e:
        out["connect_error"] = str(e).strip()
        return out
    try:
        c.autocommit = False
        cur = c.cursor()
        if conn.get("schema"):
            cur.execute(f"ALTER SESSION SET CURRENT_SCHEMA = {conn['schema']}")
        try:
            out["db_version"] = c.version
        except Exception:
            pass
        aborted = False
        for f in plan:
            fr = {"name": f["name"], "status": None, "statements": []}
            out["files"].append(fr)
            if aborted:
                fr["status"] = "SKIPPED"
                fr["statements"] = [{"index": s["index"], "status": "SKIPPED"} for s in f["statements"]]
                continue
            failed = False
            for s in f["statements"]:
                r = {"index": s["index"]}
                fr["statements"].append(r)
                if failed and f["mode"] == "tx":
                    r["status"] = "SKIPPED"
                    continue
                t0 = time.perf_counter()
                try:
                    cur.execute(s["sql"])
                    if cur.description:
                        r["columns"] = [d[0] for d in cur.description]
                        rows, total = [], 0
                        while True:
                            batch = cur.fetchmany(500)
                            if not batch:
                                break
                            for row in batch:
                                total += 1
                                if len(rows) < max_rows:
                                    rows.append([fmt_value(v) for v in row])
                        r["rows"], r["total_rows"] = rows, total
                        r["rowcount"] = total
                    else:
                        r["rowcount"] = cur.rowcount
                    r["status"] = "OK"
                except Exception as e:
                    r["status"] = "ERROR"
                    r["error"] = str(e).strip()
                    failed = True
                r["elapsed_ms"] = round((time.perf_counter() - t0) * 1000, 1)
            if f["mode"] == "tx":
                if failed:
                    c.rollback()
                    fr["status"] = "ROLLED_BACK"
                    aborted = True
                else:
                    c.commit()
                    fr["status"] = "COMMITTED"
            else:
                c.rollback()
                fr["status"] = "DONE_WITH_ERRORS" if failed else "DONE"
    finally:
        try:
            c.rollback()
        except Exception:
            pass
        c.close()
    return out


def find_ojdbc(args):
    cands = []
    if args.ojdbc_jar:
        cands.append(Path(args.ojdbc_jar))
    if os.environ.get("OJDBC_JAR"):
        cands.append(Path(os.environ["OJDBC_JAR"]))
    cands += sorted((SKILL_DIR / "lib").glob("ojdbc*.jar"))
    for c in cands:
        if c.is_file():
            return c
    mvn = shutil.which("mvn") or shutil.which("mvn.cmd")
    if not mvn:
        raise ConfigError("找不到 ojdbc jar，且沒有 mvn 可下載；請用 --ojdbc-jar 指定")
    print(f"[runner] 下載 {OJDBC_ARTIFACT} ...", file=sys.stderr)
    r = subprocess.run([mvn, "-q", "dependency:get", f"-Dartifact={OJDBC_ARTIFACT}", "-Dtransitive=false"],
                       capture_output=True, text=True, shell=os.name == "nt")
    if r.returncode != 0:
        raise ConfigError("mvn 下載 ojdbc 失敗：\n" + (r.stdout + r.stderr)[-2000:])
    repo = subprocess.run([mvn, "-q", "help:evaluate", "-Dexpression=settings.localRepository", "-DforceStdout"],
                          capture_output=True, text=True, shell=os.name == "nt").stdout.strip().splitlines()
    repo_dir = Path(repo[-1].strip()) if repo else Path.home() / ".m2" / "repository"
    g, a, v = OJDBC_ARTIFACT.split(":")
    jar = repo_dir / Path(*g.split(".")) / a / v / f"{a}-{v}.jar"
    if not jar.is_file():
        raise ConfigError(f"mvn 回報成功但找不到 {jar}")
    (SKILL_DIR / "lib").mkdir(exist_ok=True)
    dest = SKILL_DIR / "lib" / jar.name
    shutil.copy2(jar, dest)
    return dest


def run_java_backend(conn, plan, max_rows, args):
    java = shutil.which("java")
    if not java:
        raise ConfigError("找不到 java，無法使用 Java 執行引擎")
    jar = find_ojdbc(args)
    b64 = lambda s: base64.b64encode((s or "").encode("utf-8")).decode("ascii")
    if conn.get("sid"):
        url = f"jdbc:oracle:thin:@{conn['host']}:{conn['port']}:{conn['sid']}"
    else:
        url = "jdbc:oracle:thin:@" + (conn["dsn"] if conn["dsn"].startswith("(") else "//" + conn["dsn"])
    lines = [f"CONN\t{b64(url)}\t{b64(conn['user'])}\t{b64(conn.get('schema') or '')}\t{max_rows}"]
    for f in plan:
        lines.append(f"FILE\t{f['mode']}\t{b64(f['name'])}")
        for s in f["statements"]:
            lines.append(f"STMT\t{s['index']}\t{b64(s['sql'])}")
    tmp = Path(tempfile.mkdtemp(prefix="testdata-runner-"))
    try:
        plan_file, result_file = tmp / "plan.txt", tmp / "result.json"
        plan_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
        env = dict(os.environ)
        env[INTERNAL_PASSWORD_ENV] = conn["password"]
        r = subprocess.run([java, "-cp", str(jar), str(SCRIPT_DIR / "RunTestdataExecutor.java"),
                            str(plan_file), str(result_file)], env=env, capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        if not result_file.is_file():
            raise ConfigError("Java 執行引擎沒有產出結果：\n" + (r.stdout + r.stderr)[-3000:])
        out = json.loads(result_file.read_text(encoding="utf-8"))
        out["driver"] = f"Java {out.pop('javaVersion', '?')} + {jar.name}"
        return out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def merge_results(td, out):
    by_name = {f["name"]: f for f in out.get("files", [])}
    for f in td["files"]:
        fr = by_name.get(f["name"])
        f["exec_status"] = fr["status"] if fr else "SKIPPED"
        rs = {r["index"]: r for r in (fr["statements"] if fr else [])}
        for st in f["statements"]:
            if st.get("ignored"):
                st["status"] = "IGNORED"
                continue
            r = rs.get(st["index"], {"status": "SKIPPED"})
            st["status"] = r.get("status", "SKIPPED")
            for k_src, k_dst in (("rowcount", "rowcount"), ("elapsed_ms", "elapsed_ms"), ("elapsedMs", "elapsed_ms"),
                                 ("error", "error"), ("columns", "columns"), ("rows", "rows"),
                                 ("total_rows", "total_rows"), ("totalRows", "total_rows")):
                if k_src in r and r[k_src] is not None:
                    st[k_dst] = r[k_src]


# --------------------------------------------------------------------------------------
# Markdown report
# --------------------------------------------------------------------------------------

def cell(v, limit=MAX_CELL):
    if v is None:
        return "NULL"
    s = str(v).replace("\r", " ").replace("\n", " ")
    if len(s) > limit:
        s = s[:limit] + "…"
    return s.replace("|", "\\|")


ICON = {"PASS": "✅ PASS", "FAIL": "❌ FAIL", "REFUSED": "⛔ REFUSED", "INFO": "ℹ️ INFO", "ERROR": "❌ ERROR",
        "OK": "✅ OK", "SKIPPED": "⏭️ SKIPPED", "IGNORED": "➖ IGNORED", "COMMITTED": "✅ COMMITTED",
        "ROLLED_BACK": "❌ ROLLED BACK", "DONE": "✅ DONE", "DONE_WITH_ERRORS": "⚠️ DONE（有錯誤）",
        "NOT_RUN": "⏭️ 未執行"}


def render_report(ctx):
    td, conn, args = ctx["td"], ctx["conn"], ctx["args"]
    L = []
    title = td["service"] or td["dir"].resolve().name
    L.append(f"# 測試資料 SQL 執行結果 — {title}")
    L.append("")
    L.append("## 執行摘要")
    L.append("")
    L.append("| 項目 | 值 |")
    L.append("|---|---|")
    rows = [
        ("整體結果", ICON[ctx["overall"]]),
        ("結果說明", ctx.get("overall_reason", "")),
        ("模式", args.mode),
        ("開始時間", ctx["started"].strftime("%Y-%m-%d %H:%M:%S")),
        ("結束時間", ctx["ended"].strftime("%Y-%m-%d %H:%M:%S")),
        ("總耗時", f"{(ctx['ended'] - ctx['started']).total_seconds():.1f} 秒"),
        ("目標資料庫", conn.get("display") or "（未解析）"),
        ("使用者", conn.get("user") or "（未解析）"),
        ("Schema", conn.get("schema") or "（連線使用者預設）"),
        ("Profile", args.profile or "（未指定）"),
        ("設定檔", "<br>".join(conn.get("config_files") or []) or "（未使用）"),
        ("密碼來源", conn.get("password_source") or ""),
        ("執行引擎", ctx.get("driver") or "（未執行）"),
        ("資料庫版本", ctx.get("db_version") or "—"),
        ("測試資料目錄", str(td["dir"].resolve())),
        ("指定 scenarios", args.scenarios or "全部"),
        ("expectations", ctx.get("expectations_label", "")),
    ]
    for k, v in rows:
        L.append(f"| {k} | {cell(v, 500)} |")
    L.append("")
    if conn.get("notes"):
        for n in conn["notes"]:
            L.append(f"- 備註：{n}")
        L.append("")
    if ctx.get("prod_hits"):
        L.append("### ⛔ Production 偵測")
        L.append("")
        for h in ctx["prod_hits"]:
            L.append(f"- {h}")
        L.append("")
    if ctx.get("connect_error"):
        L.append("### ❌ 連線失敗")
        L.append("")
        L.append("```text")
        L.append(ctx["connect_error"])
        L.append("```")
        L.append("")

    # file overview
    L.append("## 檔案執行總覽")
    L.append("")
    L.append("| # | 檔案 | 角色 | 交易模式 | 結果 | 成功 / 失敗 / 略過 / 忽略 | 影響列數合計 | 耗時(ms) |")
    L.append("|---|---|---|---|---|---|---|---|")
    for i, f in enumerate(td["files"], 1):
        sts = f["statements"]
        cnt = Counter(st.get("status", "NOT_RUN") for st in sts)
        affected = sum(st.get("rowcount") or 0 for st in sts if st.get("status") == "OK" and st["kind"] != "PLSQL")
        el = sum(st.get("elapsed_ms") or 0 for st in sts)
        mode = "單一交易（失敗即 rollback）" if f["mode"] == "tx" else "逐句執行（唯讀，結束後 rollback）"
        L.append(f"| {i} | `{f['name']}` | {f['role']} | {mode} | {ICON.get(f.get('exec_status', 'NOT_RUN'), f.get('exec_status'))} | "
                 f"{cnt.get('OK', 0)} / {cnt.get('ERROR', 0)} / {cnt.get('SKIPPED', 0) + cnt.get('NOT_RUN', 0)} / {cnt.get('IGNORED', 0)} | "
                 f"{'—' if f['role'] == 'verification' else ('0（已 rollback）' if f.get('exec_status') == 'ROLLED_BACK' else affected)} | {el:.1f} |")
    if td["not_selected"]:
        L.append("")
        L.append("未納入本次執行的 SQL 檔：" + "、".join(f"`{n}`" for n in td["not_selected"]))
    L.append("")

    # static check
    L.append("## 靜態安全檢查")
    L.append("")
    L.append(f"- 測試 prefix：`{ctx['prefix']}`（來源：{ctx['prefix_source']}）")
    viol = [(f["name"], ln, msg) for f in td["files"] for ln, msg in f.get("violations", [])]
    warn = [(f["name"], ln, msg) for f in td["files"] for ln, msg in f.get("warnings", [])]
    L.append(f"- 違規：{len(viol)} 項{'（整批拒絕執行）' if viol else ''}")
    L.append(f"- 警告：{len(warn)} 項（不阻擋執行，SQL 不會被改寫）")
    L.append("")
    if viol:
        L.append("### 違規")
        L.append("")
        L.append("| 檔案 | 行 | 說明 |")
        L.append("|---|---|---|")
        for n, ln, msg in viol:
            L.append(f"| `{n}` | {ln} | {cell(msg, 300)} |")
        L.append("")
    if warn:
        L.append("### 警告")
        L.append("")
        L.append("| 檔案 | 行 | 說明 |")
        L.append("|---|---|---|")
        for n, ln, msg in warn:
            L.append(f"| `{n}` | {ln} | {cell(msg, 300)} |")
        L.append("")

    # statement details for write files
    L.append("## 各檔案語句明細")
    L.append("")
    for f in td["files"]:
        if f["role"] == "verification":
            continue
        L.append(f"### `{f['name']}`")
        L.append("")
        L.append("| # | 行 | 類型 | SQL 摘要 | 結果 | 影響列數 | 耗時(ms) |")
        L.append("|---|---|---|---|---|---|---|")
        for st in f["statements"]:
            L.append(f"| {st['index']} | {st['line']} | {st['kind']} | {cell(preview(st['sql']), 100)} | "
                     f"{ICON.get(st.get('status', 'NOT_RUN'), st.get('status'))} | "
                     f"{st.get('rowcount', '—') if st.get('status') == 'OK' and st['kind'] != 'PLSQL' else '—'} | {st.get('elapsed_ms', '—')} |")
        if not f["statements"]:
            L.append("| — | — | — | （檔案中沒有可執行的語句） | — | — | — |")
        errs = [st for st in f["statements"] if st.get("status") == "ERROR"]
        for st in errs:
            L.append("")
            L.append(f"**錯誤（第 {st['line']} 行）**")
            L.append("")
            L.append("```sql")
            L.append(st["sql"])
            L.append("```")
            L.append("")
            L.append("```text")
            L.append(st.get("error", ""))
            L.append("```")
        if f.get("exec_status") == "ROLLED_BACK":
            L.append("")
            L.append("> 此檔案已整檔 rollback，後續檔案皆未執行。")
        L.append("")

    # verification
    verif = next((f for f in td["files"] if f["role"] == "verification"), None)
    L.append("## Verification 結果")
    L.append("")
    if not verif:
        L.append("本次未執行 verification.sql（檔案不存在或為 cleanup-only 模式）。")
        L.append("")
    else:
        vs = [st for st in verif["statements"] if not st.get("ignored")]
        cnt = Counter(st.get("verdict", "NOT_RUN") for st in vs)
        L.append(f"PASS {cnt.get('PASS', 0)} / FAIL {cnt.get('FAIL', 0)} / ERROR {cnt.get('ERROR', 0)} / "
                 f"INFO {cnt.get('INFO', 0)} / 未執行 {cnt.get('NOT_RUN', 0) + cnt.get('SKIPPED', 0)}（每個查詢最多顯示 {args.max_rows} 列）")
        L.append("")
        L.append("| # | 行 | 預期 | 實際列數 | 判定 | 依據 |")
        L.append("|---|---|---|---|---|---|")
        for st in vs:
            exp = st.get("expect") or "—"
            L.append(f"| Q{st['index']} | {st['line']} | {cell(exp)} | {st.get('total_rows', '—')} | "
                     f"{ICON.get(st.get('verdict', 'NOT_RUN'), st.get('verdict'))} | {cell(st.get('reason') or st.get('expect_note') or '', 200)} |")
        L.append("")
        for st in vs:
            L.append(f"### Q{st['index']}（第 {st['line']} 行）— {ICON.get(st.get('verdict', 'NOT_RUN'), st.get('verdict'))}")
            L.append("")
            if st.get("expect_note"):
                L.append(f"> {st['expect_note']}")
                L.append("")
            L.append("```sql")
            L.append(st["sql"])
            L.append("```")
            L.append("")
            if st.get("status") == "ERROR":
                L.append("```text")
                L.append(st.get("error", ""))
                L.append("```")
            elif st.get("status") == "OK":
                cols = st.get("columns") or []
                rows_ = st.get("rows") or []
                total = st.get("total_rows", 0)
                if not rows_:
                    L.append("（0 列）")
                else:
                    L.append("| " + " | ".join(cell(c) for c in cols) + " |")
                    L.append("|" + "---|" * len(cols))
                    for r in rows_:
                        L.append("| " + " | ".join(cell(v) for v in r) + " |")
                    if total > len(rows_):
                        L.append("")
                        L.append(f"（共 {total} 列，僅顯示前 {len(rows_)} 列）")
            else:
                L.append("（未執行）")
            L.append("")
        if ctx.get("expectation_notes"):
            L.append("### expectations 備註")
            L.append("")
            for n in ctx["expectation_notes"]:
                L.append(f"- {n}")
            L.append("")

    # README scenario comparison
    L.append("## README Scenario 對照")
    L.append("")
    if not td["readme_exists"]:
        L.append("測試資料目錄中沒有 README.md。")
    else:
        names = list(dict.fromkeys(td["readme_mentions"] + td["inserts"]))
        if not names:
            L.append("README 與目錄中都沒有 insert-*.sql。")
        else:
            L.append("| scenario 檔 | README 有列出 | 檔案存在 | 本次執行 | 結果 |")
            L.append("|---|---|---|---|---|")
            fmap = {f["name"]: f for f in td["files"]}
            for n in names:
                f = fmap.get(n)
                L.append(f"| `{n}` | {'✅' if n in td['readme_mentions'] else '—'} | {'✅' if n in td['all_sql'] else '❌'} | "
                         f"{'✅' if f else '—'} | {ICON.get(f.get('exec_status', 'NOT_RUN'), '—') if f else '—'} |")
    L.append("")
    L.append("---")
    L.append("")
    L.append("產生工具：spring-service-sql-testdata-runner。報告不含密碼。")
    return "\n".join(L) + "\n"


# --------------------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------------------

def print_plan(td, conn, args, prefix, prefix_source, prod_hits, exp_info):
    p = print
    p("=" * 72)
    p("spring-service-sql-testdata-runner — DRY RUN（未連線資料庫）")
    p("=" * 72)
    p(f"測試資料目錄 : {td['dir'].resolve()}")
    p(f"Service      : {td['service'] or '（README 無標題）'}")
    p(f"目標資料庫   : {conn.get('display') or '（未解析）'}")
    p(f"使用者       : {conn.get('user') or '（未解析）'}")
    p(f"Schema       : {conn.get('schema') or '（連線使用者預設）'}")
    p(f"Profile      : {args.profile or '（未指定）'}")
    p(f"設定檔       : {', '.join(conn.get('config_files') or []) or '（未使用）'}")
    p(f"密碼來源     : {conn.get('password_source')}")
    for n in conn.get("notes", []):
        p(f"備註         : {n}")
    p(f"測試 prefix  : {prefix}（{prefix_source}）")
    p("")
    if prod_hits:
        p("⛔ PRODUCTION 偵測 — 執行將被拒絕：")
        for h in prod_hits:
            p(f"   - {h}")
        p("")
    p("執行計畫：")
    for i, f in enumerate(td["files"], 1):
        n_exec = sum(1 for st in f["statements"] if not st.get("ignored"))
        n_ign = sum(1 for st in f["statements"] if st.get("ignored"))
        mode = "單一交易" if f["mode"] == "tx" else "逐句/唯讀"
        p(f"  {i}. {f['name']:<36} {f['role']:<12} {mode:<8} 執行 {n_exec} 句" + (f"，忽略 {n_ign} 句" if n_ign else ""))
    if td["not_selected"]:
        p(f"  未納入：{', '.join(td['not_selected'])}")
    p("")
    viol = [(f["name"], ln, msg) for f in td["files"] for ln, msg in f.get("violations", [])]
    warn = [(f["name"], ln, msg) for f in td["files"] for ln, msg in f.get("warnings", [])]
    p(f"靜態檢查：違規 {len(viol)} 項、警告 {len(warn)} 項")
    for n, ln, msg in viol:
        p(f"  ⛔ {n}:{ln}  {msg}")
    for n, ln, msg in warn:
        p(f"  ⚠️  {n}:{ln}  {msg}")
    p("")
    verif = next((f for f in td["files"] if f["role"] == "verification"), None)
    if verif:
        p(f"verification 查詢（expectations：{exp_info}）：")
        for st in verif["statements"]:
            if st.get("ignored"):
                continue
            e = st.get("expect")
            tag = f"expect={e}" if e else st.get("expect_note", "無 expectation")
            p(f"  Q{st['index']:<3} line {st['line']:<5} hash {st['hash']}  [{tag}]")
            p(f"        {preview(st['sql'], 110)}")
    p("")
    ready = not viol and not prod_hits
    p("結論：" + ("可執行（請使用者確認後以 --mode execute 執行）" if ready else "⛔ 不可執行"))


def main(argv=None):
    ap = argparse.ArgumentParser(description="Execute spring-service-sql-testdata-generator SQL on Oracle and write a result md.")
    ap.add_argument("--dir", default="testdata", help="測試資料目錄（預設 ./testdata）")
    ap.add_argument("--mode", choices=["dry-run", "execute", "cleanup-only"], default="dry-run")
    ap.add_argument("--scenarios", help="只執行指定 scenario，逗號分隔，例如 normal-case,disabled-case")
    ap.add_argument("--project-root", default=".", help="Spring Boot 專案根目錄（找 application-{profile}.*）")
    ap.add_argument("--profile", help="Spring profile，例如 local、qa")
    ap.add_argument("--config-file", help="直接指定 application-*.yml/properties")
    ap.add_argument("--url", help="覆寫 JDBC URL，例如 jdbc:oracle:thin:@//host:1521/SERVICE")
    ap.add_argument("--user", help="覆寫資料庫帳號")
    ap.add_argument("--schema", help="覆寫 CURRENT_SCHEMA")
    ap.add_argument("--password-env", help=f"讀取密碼的環境變數名稱（預設 {DEFAULT_PASSWORD_ENV}）")
    ap.add_argument("--expectations", help="expectations 檔（預設 <dir>/expectations.yml）")
    ap.add_argument("--init-expectations", action="store_true", help="dry-run 時產生 expectations.yml 骨架（不覆蓋既有檔）")
    ap.add_argument("--max-rows", type=int, default=50, help="每個 verification 查詢在報告中最多顯示的列數")
    ap.add_argument("--driver", choices=["auto", "python", "java"], default="auto")
    ap.add_argument("--ojdbc-jar", help="Java 引擎使用的 ojdbc jar 路徑")
    ap.add_argument("--output-dir", help="結果 md 輸出目錄（預設與測試資料同目錄）")
    args = ap.parse_args(argv)

    started = dt.datetime.now()
    try:
        td = load_testdata(args)
        conn = resolve_connection(args)
    except ConfigError as e:
        print(f"[runner] 設定錯誤：{e}", file=sys.stderr)
        return EXIT_CONFIG

    prefix, prefix_source = detect_prefix(td["readme_text"])
    for f in td["files"]:
        check_file(f, prefix)
    prod_hits = production_hits(conn, args.profile)

    verif = next((f for f in td["files"] if f["role"] == "verification"), None)
    exp_path = Path(args.expectations) if args.expectations else td["dir"] / "expectations.yml"
    exp_notes = []
    if verif:
        if args.init_expectations and args.mode == "dry-run":
            if exp_path.exists():
                print(f"[runner] {exp_path} 已存在，不覆蓋。", file=sys.stderr)
            else:
                write_expectation_skeleton(exp_path, verif)
                print(f"[runner] 已產生 expectations 骨架：{exp_path}", file=sys.stderr)
        if exp_path.is_file():
            exp_notes = match_expectations(verif, load_expectations(exp_path))
            exp_label = str(exp_path)
        else:
            for st in verif["statements"]:
                st["expect"], st["expect_note"] = None, "未提供 expectations.yml"
            exp_label = "未提供（全部查詢判定為 INFO）"
    else:
        exp_label = "不適用"

    if args.mode == "dry-run":
        print_plan(td, conn, args, prefix, prefix_source, prod_hits, exp_label)
        for n in exp_notes:
            print(f"  ⚠️  {n}")
        blocked = prod_hits or any(f.get("violations") for f in td["files"])
        return EXIT_REFUSED if blocked else EXIT_PASS

    ctx = {"td": td, "conn": conn, "args": args, "started": started, "prefix": prefix,
           "prefix_source": prefix_source, "prod_hits": prod_hits, "expectations_label": exp_label,
           "expectation_notes": exp_notes}
    viol = any(f.get("violations") for f in td["files"])
    exit_code = None
    if prod_hits:
        ctx["overall"], ctx["overall_reason"] = "REFUSED", "目標疑似 production 環境，拒絕執行"
        exit_code = EXIT_REFUSED
    elif viol:
        ctx["overall"], ctx["overall_reason"] = "REFUSED", "靜態安全檢查有違規，整批拒絕執行"
        exit_code = EXIT_REFUSED
    else:
        missing = [k for k in ("url", "user", "password") if not conn.get(k)]
        if missing:
            print(f"[runner] 缺少連線資訊：{', '.join(missing)}。{conn.get('password_source') if 'password' in missing else ''}"
                  " 請用 --profile/--config-file/--url/--user 或密碼環境變數提供。", file=sys.stderr)
            return EXIT_CONFIG
        driver = args.driver
        if driver == "auto":
            try:
                import oracledb  # noqa: F401
                driver = "python"
            except ImportError:
                print("[runner] 未安裝 python-oracledb，改用 Java 執行引擎。", file=sys.stderr)
                driver = "java"
        plan = build_exec_plan(td)
        try:
            out = run_python_backend(conn, plan, args.max_rows) if driver == "python" else \
                run_java_backend(conn, plan, args.max_rows, args)
        except ConfigError as e:
            print(f"[runner] 執行引擎錯誤：{e}", file=sys.stderr)
            return EXIT_CONFIG
        ctx["driver"] = out.get("driver")
        ver = out.get("db_version") or ""
        mver = re.search(r"\d+(?:\.\d+){2,}", ver)
        ctx["db_version"] = mver.group(0) if mver else (ver or None)
        if out.get("connect_error"):
            ctx["connect_error"] = out["connect_error"]
            ctx["overall"], ctx["overall_reason"] = "FAIL", "無法連線資料庫"
            exit_code = EXIT_FAIL
        else:
            merge_results(td, out)
            if verif:
                for st in verif["statements"]:
                    if st.get("ignored"):
                        continue
                    if st.get("status") == "OK":
                        st["verdict"] = evaluate(st.get("expect"), st.get("total_rows", 0))
                    elif st.get("status") == "ERROR":
                        st["verdict"] = "ERROR"
                    else:
                        st["verdict"] = "SKIPPED"
            write_failed = [f["name"] for f in td["files"] if f["role"] != "verification" and f.get("exec_status") != "COMMITTED"]
            vbad = [st for st in (verif["statements"] if verif else []) if st.get("verdict") in ("FAIL", "ERROR")]
            if write_failed:
                ctx["overall"], ctx["overall_reason"] = "FAIL", f"檔案執行失敗：{', '.join(write_failed)}"
                exit_code = EXIT_FAIL
            elif vbad:
                ctx["overall"], ctx["overall_reason"] = "FAIL", f"verification 有 {len(vbad)} 個查詢 FAIL/ERROR"
                exit_code = EXIT_FAIL
            else:
                info_n = sum(1 for st in (verif["statements"] if verif else []) if st.get("verdict") == "INFO")
                ctx["overall"] = "PASS"
                ctx["overall_reason"] = "全部檔案成功" + (f"；{info_n} 個 verification 查詢無預期值（INFO）" if info_n else "")
                exit_code = EXIT_PASS

    ctx["ended"] = dt.datetime.now()
    out_dir = Path(args.output_dir) if args.output_dir else td["dir"]
    out_dir.mkdir(parents=True, exist_ok=True)
    report = out_dir / f"execution-result-{started.strftime('%Y%m%d-%H%M%S')}.md"
    report.write_text(render_report(ctx), encoding="utf-8")
    print(f"[runner] 結果：{ctx['overall']} — {ctx.get('overall_reason', '')}")
    print(f"[runner] 報告：{report.resolve()}")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
