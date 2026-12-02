---
name: spring-service-sql-testdata-runner
description: >
  執行 spring-service-sql-testdata-generator 產出的 testdata/ SQL（cleanup → insert-* → verification）
  到 Oracle（僅 local / QA），並產出 execution-result-*.md 執行結果報告。
  用於：執行 / 跑測試資料 SQL、把 testdata 灌進 QA DB、只跑某個 scenario、清除測試資料（cleanup-only）、
  產生 SQL 執行結果報告。
compatibility: >
  Oracle only。Python 3 + python-oracledb（thin）；不可用時退回 Java 17 + ojdbc11（mvn 下載）。
---

# Spring Service SQL TestData Runner

把 generator 產出的 `testdata/` 安全地執行到 Oracle，並留下可審閱的結果 md。
所有檢查與執行都由 `scripts/run_testdata.py` 完成；你的工作是**準備參數、產生 expectations、取得使用者確認、轉述結果**。

`scripts/run_testdata.py --help` 列出全部參數。下文以 `RUNNER` 代表 `python <本 skill 目錄>/scripts/run_testdata.py`。

## 安全底線（腳本強制，你也必須遵守）

- 只對 local / QA 執行。URL、profile、設定檔名含 `prod` / `prd` / `production` / `live` 一律拒絕，沒有任何繞過參數。
- 靜態檢查有違規就整批拒絕：TRUNCATE、DROP、ALTER、UPDATE、MERGE、CREATE 等；DELETE 沒有 WHERE 或任一 OR 分支沒有測試 prefix；verification.sql 出現非 SELECT。
- runner 不改寫 SQL。相容性警告由你提出修改建議，使用者同意後才改檔。
- 密碼只透過環境變數 `TESTDATA_DB_PASSWORD`（或 `--password-env` 指定的名稱）或設定檔取得。密碼不出現在對話、指令列、報告中；需要密碼時請使用者自己在終端機設定環境變數。
- `--mode execute` 一定要在使用者看過 dry-run 計畫並明確同意之後才執行。

## Step 1 — 找出輸入

- 測試資料目錄：預設 `./testdata`，使用者有指定就用指定路徑。目錄內應有 `cleanup.sql`、`insert-*.sql`、`verification.sql`、`README.md`。
- 連線：從 Spring 專案的 `src/main/resources/application-{profile}.yml|yaml|properties` 讀 `spring.datasource.url / username / password`，schema 取自 `spring.jpa.properties.hibernate.default_schema`。profile 不明確時問使用者（例如 local、qa）。設定檔讀不到或值是無法解析的 `${...}` / `ENC(...)` 時，改用 `--url`、`--user` 和密碼環境變數。
- 範圍：使用者只要部分 scenario 用 `--scenarios normal-case,disabled-case`；只要清資料用 `--mode cleanup-only`。

完成條件：測試資料目錄、profile（或 `--url`/`--user`）、範圍都已確定。

## Step 2 — Dry-run

```bash
RUNNER --dir <testdata> --project-root <spring 專案> --profile <profile> --mode dry-run --init-expectations
```

dry-run 不連線。它會解析連線、做 production 偵測與靜態檢查、切句，並列出 verification 查詢（序號、行號、hash）。
`--init-expectations` 在 `expectations.yml` 不存在時產生骨架，已存在則保留不動。

- 結束碼 2（REFUSED）：把違規逐項轉述給使用者，停在這裡。違規屬於 generator 產物的問題，由使用者決定是否改 SQL 或重新產生。
- 結束碼 3（設定錯誤）：依訊息補參數後重跑。
- 有相容性警告（例如多列 VALUES、未加型別的日期字串）：列出警告並附上具體修改建議，使用者同意才改 SQL 檔，改完重跑 dry-run。

完成條件：dry-run 結束碼 0，且每個警告都已告知使用者並得到處理決定。

## Step 3 — 填寫 expectations.yml

`testdata/expectations.yml` 讓 runner 判定每個 verification 查詢是 PASS 或 FAIL。對每一筆 `expect: "TODO"`：

1. 讀該查詢的 SQL，以及 README 和 insert-*.sql 中對應 scenario 的資料。
2. 算出本次執行範圍（`--scenarios`）下應該回傳的列數，寫成 `rows=N`、`rows>=N`、`rows>N`、`rows<=N`、`rows<N` 或 `rows!=N`。
3. `reason` 用一句話寫出依據，例如「normal case 插入 1 筆 TEST_BILLING_CUST_001」。
4. 預期值取決於 QA 既有資料、無法從測試資料推得時，寫 `INFO` 並在 reason 說明原因。

只執行部分 scenario 時，其他 scenario 的資料不會存在，預期列數要依實際執行範圍計算。
`sql_hash` 與 `index` 由 runner 產生，維持原值。SQL 修改後 hash 會對不上，該查詢會降為 INFO；請刪掉該筆後重跑 `--init-expectations`，或依 dry-run 列出的新 hash 更新。

完成條件：沒有任何 `TODO`，每一筆都有 reason；重跑 dry-run 時，每個查詢都顯示 `expect=...`。

## Step 4 — 取得使用者確認

把以下內容一次呈現給使用者：目標資料庫（host/service）、使用者、schema、profile、執行檔案與句數、靜態檢查結果、expectations 摘要（每個查詢的預期與依據）。
也提醒使用者：執行結束後**不會**自動 cleanup，資料會留在 DB 供本機測試；要清除請另外執行 cleanup-only。

使用者明確同意才進入 Step 5；有修改意見就回到對應步驟。

## Step 5 — 執行

```bash
RUNNER --dir <testdata> --project-root <spring 專案> --profile <profile> --mode execute [--scenarios ...]
```

- 引擎：預設 `--driver auto`，可 `import oracledb` 就用 Python，否則用 Java。沒有 `oracledb` 時先試 `python -m pip install oracledb`；安裝失敗（無網路、proxy、版本不相容）就直接用預設的 auto，或明確指定 `--driver java`。Java 引擎會用 `mvn dependency:get` 下載 ojdbc11 到本 skill 的 `lib/`，也可用 `--ojdbc-jar` 指定 jar。
- 交易：cleanup 與每個 insert 檔各自是一個交易，任一句失敗就 rollback 該檔並停止，後續檔案標為 SKIPPED。verification 逐句執行，遇錯繼續，結束後 rollback。檔案中的 `COMMIT` / `ROLLBACK` 與 SQL*Plus 指令（`SET`、`PROMPT`…）會被忽略，並在報告中列出。
- 結束碼：0 PASS / 1 FAIL / 2 REFUSED / 3 設定或引擎錯誤。結束碼 3 時不會產生報告，依訊息修正後重跑。

完成條件：產出 `testdata/execution-result-{yyyyMMdd-HHmmss}.md`，終端機印出結果與報告路徑。

## Step 6 — 回報

讀取產出的報告後，告訴使用者：

- 整體結果與報告路徑
- 失敗時：哪個檔案、第幾行、ORA 錯誤碼與訊息、可能原因（FK 順序、欄位長度、unique 衝突、NLS 日期格式…）及修改建議
- verification 的 FAIL 項目：預期與實際列數的差異
- 測試資料目前留在 DB；需要時以 `--mode cleanup-only` 清除

報告內容由 runner 產生：執行摘要、檔案總覽、靜態檢查、逐句明細（狀態／影響列數／耗時）、verification 結果表（每個查詢最多 50 列，`--max-rows` 可調）、README scenario 對照。
