# Spring Batch 6（Boot 4）整合測試

已驗證組合（2026-11，以範例每日結算批次驗證）：Spring Boot 4.1.3、Spring Batch 6.0.6、`spring-boot-starter-batch-jdbc`、Oracle 23ai Free、WireMock 3.13.2。

測試方式：**直接以 `JobOperatorTestUtils` 同步啟動整個 Job**（不經排程、不經 HTTP），再驗證 BatchStatus、各 Step 的計數、DB 結果、輸出檔、外部呼叫。

## Batch 6 與 5 的差異重點（寫錯 import 會編譯失敗）

| 類別 | Batch 6 package |
|---|---|
| `Job`、`JobExecution` | `org.springframework.batch.core.job` |
| `JobParameters`、`JobParametersBuilder`、`InvalidJobParametersException` | `org.springframework.batch.core.job.parameters` |
| `Step`、`StepExecution` | `org.springframework.batch.core.step` |
| `JobOperator`、`JobInstanceAlreadyCompleteException`、`JobRestartException` | `org.springframework.batch.core.launch` |
| `BatchStatus`、`ExitStatus` | `org.springframework.batch.core` |
| `ItemReader`/`ItemProcessor`/`ItemWriter`、`Chunk`、檔案與 JDBC reader/writer | `org.springframework.batch.infrastructure.item.*` |
| 測試工具 | `org.springframework.batch.test.JobOperatorTestUtils`（取代 `JobLauncherTestUtils`） |

- Boot 4 starter：`spring-boot-starter-batch-jdbc`（JDBC JobRepository）；測試 starter：`spring-boot-starter-batch-jdbc-test`。
- 重新啟動失敗的 Job：`jobOperator.restart(JobExecution)`，回傳新的 `JobExecution`。

## 偵測（階段一）

- Job：`@Bean Job` + `JobBuilder("<jobName>", ...)`；記下 job 名稱、Step 順序、流程（`next`、`on(...).to(...)`、decider）。
- 每個 Step：reader/processor/writer、chunk 大小、`faultTolerant()` 的 `skip(...)`、`skipLimit`、`retry`、`retryLimit`、`noSkip`、listener（SkipListener 常負責寫錯誤檔）、tasklet 內容、`allowStartIfComplete`、`startLimit`。
- 參數：`JobParametersValidator`（必填/選填）、`incrementer`、step-scope 中的 `#{jobParameters['x']}`，以及**排程或啟動程式實際怎麼組參數**（`@Scheduled` 方法、CommandLineRunner、API）。測試的 `params(...)` 要與它一致。
  - **`DefaultJobParametersValidator` 只拒絕「缺少必填 key」**。有設定選填清單時，清單外的 key **只記 WARN、不拒絕**（Batch 6.0.6 實測）。不要設計「多帶未定義參數應被拒絕」的案例，除非專案有自訂 validator。
  - 哪些參數是 identifying 決定 JobInstance：`runAt` 這類每次都不同的 identifying 參數，代表「同一營業日可以重跑」，重跑語意（覆蓋/累加/拒絕）要從規格或程式判斷。
- 檔名規則：記下輸入檔名的模式，換成模板的 `{{BATCH_INPUT_FILE_PATTERN}}`（例如 `price-{yyyyMMdd}.csv`）。
- 檔案：輸入/輸出路徑的 property（例如 `batch.input-dir`）、檔名規則（日期格式）、編碼、分隔符號、標題列（`linesToSkip`）、header/footer callback。
- 啟動方式與自動執行：
  - `spring.batch.job.enabled`（Boot 預設啟動時自動執行 Job）→ 測試 profile 一律設 `false`。
  - `@Scheduled`/`@EnableScheduling` → 找出可停用的條件（`@ConditionalOnProperty`、profile）。**找不到停用方式時**，列入確認點風險，並在 `application-it.yml` 把 cron 設為 `-`（Spring 的「停用」cron 值）——前提是 cron 由 property 提供。
- Metadata 資料表：測試 schema 需要 `BATCH_*` 表，見下方。

## 接線

### Base class

使用 `assets/templates/AbstractIntegrationTest.java`，保留 `[BATCH]` 區段：
- `BATCH_INPUT_DIR`、`BATCH_OUTPUT_DIR` 為 JVM 層級暫存目錄，`@DynamicPropertySource` 指向專案的目錄 property，每個測試前清空。
- **沒有 web starter 的純批次專案**：`webEnvironment = NONE`，並刪除 `[API]` 區段（`@LocalServerPort`、RestAssured）。否則 context 會因找不到 web server 而失敗。
- 專案有 web starter（同時有 API）：用 `RANDOM_PORT`，讓 API 與批次測試共用同一個 context；`[API]` 區段（RestAssured、`@LocalServerPort`）只在既有 base class 已有時保留，由 integration-test-gen-api 負責加入。

### 測試類別

使用 `assets/templates/BatchJobIT.java`：
- `JobOperatorTestUtils` 在 `@BeforeEach` 以注入的 `JobOperator`、`JobRepository`、`@Qualifier("<jobName>") Job` 手動建立。**不要用 `@SpringBatchTest`**（會改變 context 快取鍵，且專案有多個 Job bean 時無法自動注入）。
- `jobUtils.startJob(params)` 同步執行，回傳時 Job 已結束。
- 只測單一 Step 時可用 `jobUtils.startStep("stepName", params, new ExecutionContext())`，但整合測試以整個 Job 為主；單步測試只用在「後面步驟會掩蓋結果」的情況。

### application-it.yml（批次專案需加入）

```yaml
spring:
  batch:
    job:
      enabled: false            # 不在啟動時自動執行 Job
    jdbc:
      initialize-schema: never  # BATCH_* 表由 db/schema.sql 建立（見 oracle.md）
batch:
  scheduling:
    enabled: false              # 依專案實際的停用開關調整
```

## 測試資料（檔案）

放在 `testdata/<feature>/files/`：

| 檔案 | 用途 |
|---|---|
| `tc<NNN>-input.csv` | 輸入檔（測試時以 `TestData.copyTo` 複製到 `BATCH_INPUT_DIR`，檔名換成 Job 期望的名稱） |
| `tc<NNN>-expected-<輸出名>.csv` | 預期輸出檔內容 |
| `tc<NNN>-expected-error.csv` | 預期錯誤檔內容 |

- 多個案例共用同一份輸入時可引用前一個案例的檔案，並在案例明細註明。
- 超過約 20 行的輸入用 Java 在測試中產生（例如 `IntStream.rangeClosed(1, n)`）寫入 `BATCH_INPUT_DIR`；20 行以內直接寫 csv 檔，方便人工檢視。
- 編碼依 reader 設定（通常 UTF-8）；含中文的欄位要包含在輸入檔中。

## 斷言

| 對象 | 寫法 |
|---|---|
| Job 結果 | `execution.getStatus()`（`BatchStatus`）、`execution.getExitStatus().getExitCode()` |
| Step 是否執行 | `execution.getStepExecutions()` 的 step 名稱清單（例如失敗時後續 Step 不應執行） |
| 計數 | `getReadCount()`、`getWriteCount()`、`getFilterCount()`、`getReadSkipCount()`、`getProcessSkipCount()`、`getWriteSkipCount()`、`getSkipCount()`、`getCommitCount()`、`getRollbackCount()` |
| DB | `jdbc.queryForObject(...)`；金額用 `isEqualByComparingTo("120.00")`（不比 scale） |
| 輸出檔 | **逐行比對**：`TestData.fileLines(file)` 對 `TestData.lines("…expected….csv")`。`FlatFileItemWriter` 的最後一行（footer）後面**沒有換行**，整檔字串比對會失敗（實測）。順序有意義時用 `containsExactlyElementsOf`，無意義時（如錯誤檔，skip 順序不保證與行號一致）用 `containsExactlyInAnyOrderElementsOf` |
| 檔案不存在 | `assertThat(file).doesNotExist()` |
| 外部呼叫 | WireMock `verify(...)`；POST body 用 `equalToJson(...)` |
| 參數驗證 | `assertThatThrownBy(() -> jobUtils.startJob(bad)).isInstanceOf(InvalidJobParametersException.class)` |
| 重複執行 | 相同的 identifying 參數再次啟動已完成的 Job → `JobInstanceAlreadyCompleteException` |
| Restart | 失敗後 `jobOperator.restart(firstExecution)`；斷言新 execution 只包含未完成的 Step，且已完成 Step 的副作用沒有重複 |

### 一個案例只驗證自己的關注點

- 每個案例斷言它要驗證的那一件事（狀態、計數、DB、輸出檔、錯誤檔、外部呼叫）。**錯誤檔格式只在錯誤代碼案例中驗證**，不要在 skip 上限、chunk 邊界等案例重複斷言；否則一個缺陷會讓很多案例變紅，第一個失敗的斷言還會遮住同案例中的其他缺陷。
- 必須同時驗證多個面向的案例，用 `SoftAssertions.assertSoftly(...)`，一次回報所有不符。
- 有外部呼叫步驟（例如最後通知）的 Job，在 `@BeforeEach` 設定預設成功的 stub（模板已示範），專注前段步驟的案例才不會被後段失敗干擾。

### Commit 次數

- 已實測（Batch 6.0.6）：chunk 大小 c、筆數 c+1 → `commitCount = 2`。
- 筆數剛好等於 c 時，框架可能多一次空 chunk 的提交，**不要斷言 commitCount**，改驗證 write 數與資料完整。
- 規格寫「每 N 筆提交一次」時，以「chunk 中途失敗後，前面已提交的 chunk 仍保留」來驗證提交語意，比斷言次數更可靠。

### Skip 計數的注意事項（實測）

- 解析錯誤（`FlatFileParseException`）計入 **read skip**；processor 丟出的例外計入 **process skip**。
- 有 processor skip 時，Batch 會把該 chunk 重新處理，`SkipListener.onSkipInProcess` 的呼叫時間晚於同一 chunk 的 read skip，因此**錯誤檔的行順序可能與輸入檔順序不同**。
- `skipLimit(n)`：第 n+1 次 skip 使 Step `FAILED`。skip 上限的邊界案例要測「剛好 n 筆」與「n+1 筆」。

## 失敗分類補充（階段三）

| 症狀 | 分類 |
|---|---|
| `Input resource must exist`，但案例本來就是測「有輸入檔」 | 測試問題：檔名或目錄 property 錯 |
| context 啟動時自動執行了 Job、或 Job 在測試前就有 execution | 環境問題：`spring.batch.job.enabled` 或排程未停用 |
| `ORA-00942`（表格不存在）且表名為 `BATCH_*` | 環境問題：schema.sql 缺 metadata 表 |
| 外部 POST 得到 `RST_STREAM` / `Stream cancelled` | 環境問題：WireMock 沒有 `http2PlainDisabled(true)` |
| 重跑時 `ORA-00001`、資料重複、或 Job 在既有資料上 `FAILED` | 依規格判斷：若規格要求可重跑/冪等 → 疑似缺陷 |
