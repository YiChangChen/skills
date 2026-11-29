---
name: integration-test-gen-batch
description: 為 Spring Boot 4 + Maven + Oracle 專案的 Spring Batch Job 產生整合測試：測試案例文件（Markdown）、JUnit 5 + JobOperatorTestUtils 測試程式碼、測試資料（@Sql、輸入檔、預期輸出檔/錯誤檔、WireMock stub），來源可為規格書（Markdown/文字/docx/PDF/xlsx）、程式碼或兩者。驗證 BatchStatus、Step 計數（read/write/skip）、DB 結果、輸出檔、skip 上限、restart 與重跑。分三階段：分析→使用者確認→產生→執行並回報疑似缺陷。Use when the user asks to generate integration tests, IT test cases, or test data for a batch job / Spring Batch / 批次 / 排程作業 from a spec or source code, e.g. 「幫每日結算批次產生整合測試」「依規格書產生批次整合測試」「generate integration tests for the settlement job」, or invokes /integration-test-gen-batch. For REST APIs use integration-test-gen-api instead. If the user only wants test-case documents (manual QA test cases) without test code, use test-case-gen instead.
---

# integration-test-gen-batch

為 **Spring Boot 4.x + Maven + Oracle** 專案，針對一個 Spring Batch Job 產生整合測試的三樣產出：

1. 測試案例文件 `docs/test-cases/<feature>.md`
2. 測試程式碼 `src/test/java/<feature-package>/<Feature>IT.java`
3. 測試資料 `src/test/resources/testdata/<feature>/`

技術棧固定為：Spring Batch 6，以 `JobOperatorTestUtils` **同步啟動整個 Job**（不經排程、不經 HTTP）；Testcontainers `gvenzl/oracle-free`（`@ServiceConnection`、singleton）；輸入/輸出檔放在 JVM 層級暫存目錄；外部 HTTP 呼叫以 WireMock（singleton `WireMockServer`）模擬。版本組合與寫法見 references/spring-batch.md。

**範圍**：本 skill 只處理 Spring Batch Job。目標是 REST API 時，請使用者改用 `integration-test-gen-api`。

以下 `<skill目錄>` 指本檔案所在目錄。

## 呼叫方式

```
/integration-test-gen-batch <功能名稱或 Job 名稱> [--spec <路徑>] [--src <路徑或package>] [--priority P0,P1] [--yes]
```

也接受自然語言（「幫 dailySettlementJob 產生整合測試，規格在 docs/spec/settlement.docx」）。從語句中解析出相同的參數。

- `<功能名稱>`：用於檔名、案例 ID、類別名稱（見下方佔位符表）。給的是 Job 名稱時，功能名稱取 Job 名稱去掉 `Job` 字尾轉 kebab-case。
- `--priority`：只產生指定優先級；預設全部。
- `--yes`：跳過階段一的確認點，採用預設決策：差異以規格為準、pom.xml 照加、缺 DDL 的案例 `@Disabled`、VARCHAR2 維持 CHAR 語意。

**每次只處理一個 Job。** 使用者要求「所有批次」時，先列出 Job 清單請他挑一個。

## 開始前：前置檢查

依序檢查，任何一項不符就停下來告訴使用者：

1. 專案根目錄有 `pom.xml` 與 `mvnw`。沒有 `mvnw` → 請使用者加入 Maven Wrapper（本 skill 只透過 `./mvnw` 執行）。
2. `pom.xml` 的 Spring Boot 版本為 4.x（parent 或 BOM），且有 `spring-boot-starter-batch*`。3.x 以下 → 不支援，停止。
3. 找到目標 `Job` bean（`JobBuilder("<jobName>", ...)`）。找不到或目標其實是 REST API → 告知使用者改用 `integration-test-gen-api`，停止。
4. 讀取 [references/spring-batch.md](references/spring-batch.md)、[references/oracle.md](references/oracle.md)、[references/test-design.md](references/test-design.md)、[references/traceability.md](references/traceability.md)。Job 有外部 HTTP 呼叫時讀 [references/wiremock.md](references/wiremock.md)。

## 判斷輸入模式

| 模式 | 條件 | 預期結果的依據 |
|---|---|---|
| `spec` | 只依規格書 | 規格書 |
| `code` | 沒有規格書 | 現有程式行為（特徵測試：**通過不代表正確**） |
| `both` | 規格書與程式碼都要參考、比對 | 規格書；不一致處列入差異清單由使用者裁決 |

- `--spec` 指定或使用者提到規格書 → 有規格。未指定時，在 `docs/`、`spec/`、專案根目錄找檔名含功能名稱或 Job 名稱的 `.md/.txt/.docx/.pdf/.xlsx`；找到多個或不確定時問使用者。
- 使用者明確要求「比對」或同時指定 `--spec` 與 `--src` → `both`。只給規格書 → `spec`。
- `spec` 模式下專案已有實作時：仍要讀程式碼，但**只用於接線**（Job/Step 名稱、目錄 property、檔名模式、參數組法、排程停用方式、外部呼叫的 property 名稱），**絕不從程式碼推導預期結果**，也**不列差異清單**——不一致會在階段三以疑似缺陷呈現。
- 專案中還沒有實作（契約先行）：模式 `spec`，階段三只編譯不執行，並在報告中說明。

模式一定要寫在案例文件的開頭與最終報告中。

### 讀取規格書

- `.md` / `.txt`：直接 Read。
- `.pdf`：用 Read 工具（大於 10 頁要分段用 `pages` 參數），流程圖與表格圖片要一併看。
- `.docx`：`python3 -I <skill目錄>/scripts/docx_to_text.py <檔案>`，輸出含標題層級與表格的 Markdown（只用 Python 標準函式庫）。docx 內嵌圖片（流程圖）會顯示為 `[圖片]`；若流程圖對案例設計重要，請使用者另存 PDF 提供。
- `.xlsx`：`python3 -I <skill目錄>/scripts/xlsx_to_text.py <檔案>`（`--sheet <名稱>` 只轉一個工作表），每個工作表輸出一張 Markdown 表格（只用 Python 標準函式庫）。合併儲存格的值在範圍左上角；公式只取快取值；不含圖片與註解。來源依據寫成 `<檔名> <工作表名>!<儲存格>`。

## 佔位符（模板中的 `{{...}}`）

| 佔位符 | 意義 | 範例 |
|---|---|---|
| `{{BASE_PACKAGE}}` | `@SpringBootApplication` 類別所在 package | `com.example.settlement` |
| `{{FEATURE_PACKAGE}}` | **Job 設定類別所在 package**（IT 類別放這裡） | `com.example.settlement.job` |
| `{{JOB_NAME}}` | Job bean 名稱 | `dailySettlementJob` |
| `{{feature}}` | 功能名稱 kebab-case（檔名、目錄）；未指定時取 Job 名稱去掉 `Job` 字尾 | `daily-settlement` |
| `{{Feature}}` | `{{feature}}` 的 PascalCase（類別名 `<Feature>IT`，不另加 `Job` 字尾） | `DailySettlement` |
| `{{FEATURE}}` | `{{feature}}` 轉大寫、**保留連字號**（案例 ID） | `DAILY-SETTLEMENT` |
| `{{FEATURE_TITLE}}` | 中文功能名稱 | `每日結算` |
| `{{MODE}}` | `spec` / `code` / `both` | |
| `{{BATCH_INPUT_DIR_PROPERTY}}` / `{{BATCH_OUTPUT_DIR_PROPERTY}}` | Job 讀取/輸出檔案目錄的 property | `batch.input-dir` |
| `{{BATCH_INPUT_FILE_PATTERN}}` | 輸入檔名模式，日期以 `{yyyyMMdd}` 表示 | `price-{yyyyMMdd}.csv` |
| `{{SERVICE_CONST}}` | 外部服務的 WireMockServer 常數名 | `ACCOUNTING` |
| `{{SERVICE_BASE_URL_PROPERTY}}` | 該服務 base-url 的 property | `accounting.base-url` |

模板中的範例方法（`importXxxStep`、`XXX` 表格、`/external/path`）全部要換成實際案例，不可遺留。

**區段標記**：`AbstractIntegrationTest.java`、`BatchJobIT.java`、`application-it.yml`、`pom-snippet.xml` 中以 `[API]`、`[BATCH]`、`[EXTERNAL]`、`[JPA]`、`[JWT]` 標示的區段：
- 行尾標記（`// [X]`）表示該行屬於 X；`[X] begin` 與 `[X] end` 之間的整段屬於 X（import 行也有標記）。
- 本 skill 保留 `[BATCH]`；Job 有外部 HTTP 呼叫保留 `[EXTERNAL]`；有 JPA Entity 保留 `[JPA]`。`[API]`、`[JWT]` 只在**既有** base class / 設定已含這些區段時保留（由 integration-test-gen-api 建立）。
- `webEnvironment`：專案**沒有 web starter** → `NONE`；有 web starter（同時有 API）→ `RANDOM_PORT`，讓 API 與批次測試共用同一個 Spring context。
- 不適用的區段整段刪除；保留的區段刪掉標記註解本身；模板開頭的 `TEMPLATE` 說明註解也刪掉。

## 階段一：分析（結束時停下來確認）

### 1-1 蒐集事實

依 spring-batch.md「偵測」逐項蒐集：

- **Job 結構**：Step 順序與流程（`next`、`on(...).to(...)`、decider）；每個 Step 的 reader/processor/writer 或 tasklet、chunk 大小、`faultTolerant()` 的 skip/retry 設定與上限、listener（錯誤檔）、`allowStartIfComplete`、`startLimit`。
- **參數**：validator（必填/選填）、identifying 參數、incrementer、**排程或啟動程式實際怎麼組參數**。
- **檔案**：輸入/輸出目錄 property、檔名模式、編碼、分隔符號、標題列、header/footer。
- **啟動與排程**：`spring.batch.job.enabled`、`@Scheduled`/`@EnableScheduling` 與其停用開關。
- **商業規則**：逐筆驗證規則與錯誤代碼、篩選條件、彙總/計算規則、寫入語意（insert/upsert）、重跑語意。
- **資料層**：涉及的表格（常只出現在 SQL 中，沒有 Entity）、FK、sequence、唯一鍵、欄位型別與長度；`BATCH_*` metadata 表。
- **外部依賴**：`RestClient`/`WebClient` 等呼叫、base-url property、request body 格式、錯誤處理、是否設定 timeout。
- **既有測試慣例**：`src/test` 下是否已有 `AbstractIntegrationTest`、`*IT.java`、`application-it.yml`、`db/schema.sql`。**已有就沿用，不要重新產生**，只補上缺少的區段：
  - 既有 base class 由 integration-test-gen-api 建立（有 `[API]` 區段）→ 保留 `RANDOM_PORT` 與 `[API]`，補上 `[BATCH]` 區段、batch 測試依賴，並在確認點列出。
  - 既有 base class 用 `@RegisterExtension WireMockExtension` → 在確認點提出改為 singleton（見 wiremock.md）。
- **無法推導的 Oracle 物件**：預存程序（`SimpleJdbcCall`、`{call ...}`、`StoredProcedureItemReader`）、PL/SQL package、view、trigger、DB link → 列入「需提供 DDL」清單。

### 1-2 設計測試案例

依 [references/test-design.md](references/test-design.md) 的通用方法與「批次 Job 設計清單」設計，每個案例要有優先級、類型、來源依據。

### 1-3 準備變更提案與發現

- **Schema**：依 [references/oracle.md](references/oracle.md) 推導 `src/test/resources/db/schema.sql`（合併，不覆蓋）：開頭放 `BATCH_*` metadata 表（「Spring Batch metadata 表」一節），再放應用程式表格（沒有 Entity 時用「沒有 Entity 的表格」預設；約束依「約束依模式決定」）。
- **pom.xml**：比對 [assets/templates/pom-snippet.xml](assets/templates/pom-snippet.xml)，列出缺少的依賴與外掛（`[BATCH]`，純批次專案不加 `[API]` 的 rest-assured）。
- **差異清單**（僅 `both`）：規格與程式**都有定義但不一致**的項目。每項寫出 規格內容 / 程式行為 / 位置（規格章節 + `檔案:行號`）/ 影響的案例 ID。
- **規格缺口**（`spec`、`both`）：規格沒定義、定義模糊、兩條規則都可能適用、或規格要求在技術上無法斷言的項目。列入「風險與待確認事項」，不設計會失敗的斷言，除非使用者裁決要測。
- **風險**：無 timeout、資料被默默略過（例如 INNER JOIN 丟掉無對應資料）、日期欄位含時間、時區、VARCHAR2 BYTE/CHAR 未知等。
- **重複執行**：`docs/test-cases/<feature>.md` 已存在時，依 [references/traceability.md](references/traceability.md) 的合併規則計算變更摘要。

### 1-4 寫出草稿並停下來

把案例寫進 `docs/test-cases/<feature>.md`（狀態：`草稿`，格式見 [assets/templates/test-cases.md](assets/templates/test-cases.md)），然後在對話中呈現確認點。依模式取捨區塊（`[僅 both]` 等標記不要照抄出來）：

```
## 階段一確認點：<feature>（模式：<spec|code|both>）

[僅 code] ⚠️ 本模式的預期結果依「現有程式行為」產生，測試通過不代表行為正確。

Job：<jobName>，Step：<step1 → step2 → ...>
啟動參數：<依排程程式，例如 businessDate + runAt>；自動執行/排程停用方式：<property>
檔案：輸入 <property>/<檔名模式>，輸出 <property>/<檔名>；測試使用暫存目錄
webEnvironment：<NONE（純批次專案）/ RANDOM_PORT（與 API 共用 context）>

測試案例：共 N 個（P0: a, P1: b, P2: c）→ 詳見 docs/test-cases/<feature>.md
  <精簡表格：ID | 標題 | 優先級 | 類型>

[僅 both] 差異清單（請逐項決定以哪邊為準，未回覆者以規格為準）：
  D1. <項目>：規格 <內容>（<規格檔> §<章節>）／程式 <行為>（<檔案>.java:<行>）→ 影響 <案例 ID>

[spec/both] 規格缺口：
  G1. <說明> → 處理方式：列為風險，不設計案例

[僅 code] 可疑的現有行為（測試會依現有行為通過，請判斷是否為缺陷）：
  S1. <行為>（<檔案>.java:<行>）→ <案例 ID>

外部依賴：<服務> → WireMock（property <name>）
取決於推導約束的案例：<案例 ID>：結果取決於推導的 <約束>，正式環境若無此約束，症狀將是 <…>

需提供 DDL（未提供者相關案例將標 @Disabled）：
  - <物件名>（<檔案>.java:<行> 呼叫）→ 影響 <案例 ID>

pom.xml 將新增：<依賴清單>
schema.sql 將新增／修改：BATCH_* metadata 表；<表格、sequence>（推導自 <來源>，請與正式環境 DDL 核對）
既有測試基礎設施的修改：<例如 base class 加入 [BATCH] 區段>

風險提醒：
  - VARCHAR2 BYTE/CHAR：<欄位清單> 可能存中文。正式環境是 BYTE 還是 CHAR？未回覆將維持 CHAR。
  - <其他風險>

請回覆：要調整的案例、差異裁決、是否同意修改 pom.xml、BYTE/CHAR，或「確認」繼續。
也可以說「只產 P0、P1」。
```

確認點的規則：不適用的行整行刪除；適用但沒有內容的區塊寫「無」（例如「需提供 DDL：無」），讓使用者知道有檢查過。

**沒有 `--yes` 就必須停在這裡等使用者回覆。** 使用者的修改要回寫到案例文件，再進入階段二。

## 階段二：產生（不中途停下）

1. 文件狀態改為 `已確認`，套用使用者的裁決（差異以程式為準的項目，案例預期改為程式行為並在備註「依使用者裁決 D1 以程式為準」）。
2. 修改 `pom.xml`（只在使用者同意後；以 `<!-- integration-test-gen -->` 註解標示新增區塊）。
3. 共用基礎設施（不存在才建立，存在則只做必要的增補），放在 `src/test/java/<BASE_PACKAGE 路徑>/support/`：
   - `AbstractIntegrationTest.java` ← [模板](assets/templates/AbstractIntegrationTest.java)
   - `TestData.java` ← [模板](assets/templates/TestData.java)
   - `src/test/resources/application-it.yml` ← [模板](assets/templates/application-it.yml)（`spring.batch.job.enabled: false`、`initialize-schema: never`、依專案實際開關停用排程）
   - `src/test/resources/db/schema.sql`（合併）；使用者提供的 DDL 放 `db/schema-extra.sql`
4. 測試資料 `src/test/resources/testdata/<feature>/`：
   - `cleanup.sql`：開頭依 FK 反向順序清 `BATCH_*` 表（oracle.md 有範例），再清應用程式表格
   - `seed.sql`：共用前置資料；只有個別案例需要的資料放 `tc<NNN>-seed.sql`
   - `files/tc<NNN>-input.csv`、`files/tc<NNN>-expected-<輸出名>.csv`、`files/tc<NNN>-expected-error.csv`（見 spring-batch.md「測試資料」；超過約 20 行的輸入改在測試中產生）
   - `wiremock/<service>-<情境>.json`（外部服務回應 body 或預期 request body）
   - 資料規則見 [references/oracle.md](references/oracle.md)「測試資料」；身分證字號用 `python3 -I <skill目錄>/scripts/gen_tw_id.py <數量> --seed <固定值>` 產生，**不要自己心算檢核碼**。
5. 測試類別 `<Feature>IT.java` ← [BatchJobIT.java](assets/templates/BatchJobIT.java)：
   - 一個案例一個 `@Test` 方法，依 Step 或關注點用 `@Nested` 分組；命名與 `@DisplayName` 依 [references/traceability.md](references/traceability.md)。
   - `params(...)` 與排程程式組參數的方式一致；需要「同一個 JobInstance」的案例（重跑被拒、restart）用固定的 `RUN_AT`。
   - 有外部呼叫步驟時保留 `@BeforeEach` 中預設成功的 stub。
   - **一個案例只驗證自己的關注點**；多面向案例用 `SoftAssertions`（見 spring-batch.md）。
   - 輸出檔**逐行比對**（`TestData.fileLines` vs `TestData.lines`）；錯誤檔用不分順序的比對。DB 金額用 `isEqualByComparingTo`。
   - **WireMock 方法逐一 static import，不用 `WireMock.*`**；啟動 Job 的方法宣告 `throws Exception`。
   - 缺 DDL 的案例：`@Disabled("缺少 DDL：<物件名>")`。
   - 依規格寫、且已知與程式不符（差異以規格為準）的案例：照規格寫斷言，不要遷就程式。

## 階段三：執行與修正（不中途停下）

1. `docker info` 確認 Docker 可用；不可用 → 停下來請使用者啟動 Docker，產出保留。
2. 執行：`./mvnw -B verify -Dit.test=<Feature>IT -Dtest=NONE -Dsurefire.failIfNoSpecifiedTests=false`（log 導到 `target/itg-run-<n>.log`；單一 `@Nested`：`-Dit.test='<Feature>IT$<Nested>'`）
3. 依失敗類型處理：

| 失敗類型 | 判斷 | 處理 |
|---|---|---|
| 編譯錯誤 | `COMPILATION ERROR` | 修測試程式（常見：Batch 5 的 import，見 spring-batch.md 對照表） |
| 容器啟動逾時 | `Timed out waiting for ...`、`Container startup failed` | 檢查 `docker info` 記憶體，等 1～2 分鐘後重跑；**不修改程式、不算修正輪數**；重試 3 次仍失敗 → 停下來回報 |
| 環境／設定錯誤 | context 起不來、`ORA-00942`（`BATCH_*` 不存在）、Job 在啟動時被自動執行、`Input resource must exist`（但案例本來有輸入檔）、WireMock `Request was not matched`、外部 POST 得到 `RST_STREAM`（見 spring-batch.md「失敗分類補充」與 wiremock.md） | 修 schema.sql / 測試資料 / 設定 / stub / base class |
| 斷言失敗，依規格的案例（`spec`、`both`） | 實際結果與規格預期不同 | **不改斷言**。列為「疑似缺陷」，記錄預期 vs 實際 |
| 斷言失敗，`code` 模式或已裁決以程式為準 | 測試沒正確描述現有行為 | 修測試 |
| 已設計的案例意外失敗於未預期的例外（如 ORA-12899、ORA-00001、NullPointerException） | Job/Step `FAILED` 且非案例預期 | 讀 log 確認根因；屬程式行為 → 疑似缺陷（`code` 模式列為可疑的現有行為），不把意外例外寫成預期值 |

- 區分「測試寫錯」與「真的缺陷」時要讀 log 確認根因（`execution.getAllFailureExceptions()`、Step 的 exit description）。
- **修正輪數上限 5 輪**：每次「修改了程式或資料後重跑」算一輪；容器逾時的純重試不算。
4. 疑似缺陷的案例：保留正確斷言，測試會是紅燈。**不要**加 `@Disabled` 隱藏它。
5. 5 輪後仍有非缺陷類失敗 → 停止修正，在報告中列出未解決項目與最後的錯誤訊息。

## 最終報告

1. 回填 `docs/test-cases/<feature>.md`：每個案例的「執行結果」（✅ 通過 / ❌ 疑似缺陷 / ⏸ 停用 / ⚠️ 未解決）、文件狀態改為 `已執行`、補上「疑似缺陷」與「風險與待確認事項」。
2. 在對話中輸出摘要：
   - 模式（`code` 模式加註「通過不代表正確」）、Job 與 Step、案例數、通過/失敗/停用數
   - 修正輪數、最後一次執行的完整 `./mvnw` 指令（方便使用者重跑）
   - 疑似缺陷清單（預期 vs 實際、建議修正位置 `檔案:行號`；一個缺陷一個 ID，列出所有受影響案例）
   - `code` 模式：可疑的現有行為
   - 規格缺口與風險
   - 修改與新增的檔案清單
   - 使用者後續事項：核對 schema.sql（含推導的約束）、提供 DDL、確認 BYTE/CHAR；可在 `~/.testcontainers.properties` 加 `testcontainers.reuse.enable=true` 加速本機執行（但同時跑多個專案時會共用容器，見 oracle.md）

## 語言

文件、`@DisplayName`、報告用繁體中文；類別、方法、變數、檔名用英文。
