#!/usr/bin/env python3
"""Convert an .xlsx specification (field definitions, code tables, rules) to Markdown tables.

Standard library only (zipfile + xml), so no installation is required.
- One "## <sheet name>" section per worksheet, in workbook order; hidden sheets are marked.
- Merged cells: the value stays in the top-left cell, the rest of the range is left empty
  and the merged ranges are listed under the table.
- Formulas: the cached value is used (the formula itself is not evaluated).
- Dates stored as serial numbers are converted to ISO format when the cell style is a date format.
- Images, charts and comments are not extracted.

Usage:
  python3 xlsx_to_text.py <file.xlsx> [-o output.md] [--sheet NAME]
"""
import argparse
import datetime as dt
import posixpath
import re
import sys
import zipfile
import xml.etree.ElementTree as ET

M = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PR = "{http://schemas.openxmlformats.org/package/2006/relationships}"

BUILTIN_DATE_FMTS = set(range(14, 23)) | {45, 46, 47}


def col_index(ref: str) -> int:
    letters = re.match(r"[A-Z]+", ref).group(0)
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def split_ref(ref: str):
    m = re.match(r"([A-Z]+)(\d+)", ref)
    return int(m.group(2)) - 1, col_index(m.group(1))


def rich_text(si) -> str:
    # <si><t>..</t></si> or <si><r><t>..</t></r>...</si>; skip phonetic runs (<rPh>)
    parts = []
    for node in si:
        if node.tag == M + "t":
            parts.append(node.text or "")
        elif node.tag == M + "r":
            t = node.find(M + "t")
            if t is not None:
                parts.append(t.text or "")
    return "".join(parts)


def load_shared_strings(z) -> list:
    try:
        root = ET.fromstring(z.read("xl/sharedStrings.xml"))
    except KeyError:
        return []
    return [rich_text(si) for si in root.findall(M + "si")]


def load_date_styles(z) -> set:
    """Indexes of cellXfs whose number format is a date/time format."""
    try:
        root = ET.fromstring(z.read("xl/styles.xml"))
    except KeyError:
        return set()
    custom = {}
    numfmts = root.find(M + "numFmts")
    if numfmts is not None:
        for nf in numfmts.findall(M + "numFmt"):
            code = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", nf.get("formatCode") or "").lower()
            custom[int(nf.get("numFmtId"))] = bool(re.search(r"[ymdhs]", code))
    dates = set()
    xfs = root.find(M + "cellXfs")
    if xfs is not None:
        for i, xf in enumerate(xfs.findall(M + "xf")):
            fid = int(xf.get("numFmtId") or 0)
            if fid in BUILTIN_DATE_FMTS or custom.get(fid):
                dates.add(i)
    return dates


def serial_to_iso(value: str, date1904: bool) -> str:
    try:
        f = float(value)
    except ValueError:
        return value
    base = dt.datetime(1904, 1, 1) if date1904 else dt.datetime(1899, 12, 30)
    d = base + dt.timedelta(days=f)
    if abs(f - round(f)) < 1e-9:
        return d.strftime("%Y-%m-%d")
    if f < 1:
        return d.strftime("%H:%M:%S")
    return d.strftime("%Y-%m-%d %H:%M:%S")


def fmt_number(value: str) -> str:
    # Excel stores binary floats (0.30000000000000004); show 15 significant digits like Excel does
    try:
        f = float(value)
    except ValueError:
        return value
    if f.is_integer() and abs(f) < 1e15:
        return str(int(f))
    return format(f, ".15g")


def col_letters(idx: int) -> str:
    s = ""
    idx += 1
    while idx:
        idx, rem = divmod(idx - 1, 26)
        s = chr(65 + rem) + s
    return s


def cell_value(c, shared, date_styles, date1904) -> str:
    t = c.get("t")
    v = c.find(M + "v")
    if t == "inlineStr":
        is_ = c.find(M + "is")
        return rich_text(is_) if is_ is not None else ""
    if v is None or v.text is None:
        return ""
    raw = v.text
    if t == "s":
        try:
            return shared[int(raw)]
        except (IndexError, ValueError):
            return raw
    if t == "b":
        return "TRUE" if raw == "1" else "FALSE"
    if t in ("str", "e"):
        return raw
    style = int(c.get("s") or 0)
    if style in date_styles:
        return serial_to_iso(raw, date1904)
    return fmt_number(raw)


def esc(text: str) -> str:
    return text.replace("|", "\\|").replace("\r\n", "\n").replace("\n", "<br>").strip()


def sheet_paths(z):
    wb = ET.fromstring(z.read("xl/workbook.xml"))
    pr = wb.find(M + "workbookPr")
    date1904 = pr is not None and pr.get("date1904") in ("1", "true")
    rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
    targets = {r.get("Id"): r.get("Target") for r in rels.findall(PR + "Relationship")}
    out = []
    for s in wb.find(M + "sheets").findall(M + "sheet"):
        target = targets.get(s.get(R + "id"), "")
        path = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join("xl", target))
        out.append((s.get("name"), path, s.get("state") in ("hidden", "veryHidden")))
    return out, date1904


def convert_sheet(z, path, shared, date_styles, date1904):
    root = ET.fromstring(z.read(path))
    cells = {}
    data = root.find(M + "sheetData")
    if data is not None:
        for row in data.findall(M + "row"):
            for c in row.findall(M + "c"):
                ref = c.get("r")
                if not ref:
                    continue
                val = cell_value(c, shared, date_styles, date1904)
                if val != "":
                    cells[split_ref(ref)] = val
    merges = []
    mc = root.find(M + "mergeCells")
    if mc is not None:
        merges = [m.get("ref") for m in mc.findall(M + "mergeCell") if m.get("ref")]
    if not cells:
        return "（空白工作表）"
    rows = sorted({r for r, _ in cells})
    max_c = max(c for _, c in cells)
    for ref in merges:  # a merge reaching past the last filled column still widens the table
        if ":" in ref:
            r0, _ = split_ref(ref.split(":")[0])
            if r0 in rows:
                max_c = max(max_c, split_ref(ref.split(":")[1])[1])
    min_c = min(c for _, c in cells)
    table = [[esc(cells.get((r, c), "")) for c in range(min_c, max_c + 1)] for r in rows]
    width = max_c - min_c + 1
    lines = ["| " + " | ".join(table[0]) + " |", "|" + "---|" * width]
    lines += ["| " + " | ".join(r) + " |" for r in table[1:]]
    first_row = rows[0] + 1
    first_col = col_letters(min_c)
    lines.append("")
    lines.append(f"（表格起點：{first_col}{first_row}；空白列已省略）")
    if merges:
        lines.append(f"合併儲存格：{', '.join(merges)}（值在範圍左上角，其餘格留空）")
    return "\n".join(lines)


def convert(path: str, only=None) -> str:
    with zipfile.ZipFile(path) as z:
        shared = load_shared_strings(z)
        date_styles = load_date_styles(z)
        sheets, date1904 = sheet_paths(z)
        blocks = []
        for name, spath, hidden in sheets:
            if only and name != only:
                continue
            title = f"## {name}" + ("（隱藏工作表）" if hidden else "")
            try:
                body = convert_sheet(z, spath, shared, date_styles, date1904)
            except KeyError:
                body = "（無法讀取：可能是圖表工作表）"
            blocks.append(title + "\n\n" + body)
    return "\n\n".join(blocks) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("xlsx")
    ap.add_argument("-o", "--output")
    ap.add_argument("--sheet", help="only convert this worksheet")
    a = ap.parse_args()
    md = convert(a.xlsx, a.sheet)
    if a.output:
        with open(a.output, "w", encoding="utf-8") as f:
            f.write(md)
    else:
        sys.stdout.write(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
