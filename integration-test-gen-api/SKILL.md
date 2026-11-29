---
name: integration-test-gen-api
description: 為 Spring Boot 4 + Maven + Oracle 專案的 REST API 產生整合測試：測試案例文件（Markdown）、JUnit 5 + RestAssured 測試程式碼、測試資料（@Sql、request/response JSON、WireMock stub），來源可為規格書（Markdown/文字/docx/PDF/xlsx）、程式碼或兩者。分三階段：分析→使用者確認→產生→執行並回報疑似缺陷。Use when the user asks to generate integration tests, IT test cases, or test data for REST endpoints / controllers / APIs from a spec or source code, e.g. 「幫訂單 API 產生整合測試」「依規格書產生 API 整合測試」「generate integration tests for the order API」, or invokes /integration-test-gen-api. For Spring Batch jobs use integration-test-gen-batch instead. If the user only wants test-case documents (manual QA test cases) without test code, use test-case-gen instead.
---

# integration-test-gen-api

為 **Spring Boot 4.x + Maven + Oracle** 專案，針對一組 REST endpoint（一個功能模組）產生整合測試的三樣產出：

1. 測試案例文件 `docs/test-cases/<feature>.md`
2. 測試程式碼 `src/test/java/<feature-package>/<Feature>IT.java`
3. 測試資料 `src/test/resources/testdata/<feature>/`

技術棧固定為：`@SpringBootTest(RANDOM_PORT)` + RestAssured、Testcontainers `gvenzl/oracle-free`（`@ServiceConnection`、singleton）、WireMock（singleton `WireMockServer`）、JWT 測試 token。版本組合見 references/spring-boot-4.md。

**範圍**：本 skill 只處理 REST API。目標是 Spring Batch Job 時，請使用者改用 `integration-test-gen-batch`。

以下 `<skill目錄>` 指本檔案所在目錄。

## 呼叫方式

```
/integration-test-gen-api <功能名稱> [--spec <路徑>] [--src <路徑或package>] [--priority P0,P1] [--yes]
```

也接受自然語言（「幫訂單 API 產生整合測試，規格在 docs/spec/order.docx」）。從語句中解析出相同的參數。

- `<功能名稱>`：用於檔名、案例 ID、類別名稱（見下方佔位符表）。
- `--priority`：只產生指定優先級；預設全部。
- `--yes`：跳過階段一的確認點，採用預設決策：差異以規格為準、pom.xml 照加、缺 DDL 的案例 `@Disabled`、VARCHAR2 維持 CHAR 語意。

**每次只處理一個功能模組或一組 endpoint。** 使用者要求「整份規格」時，先列出模組清單請他挑一個。

## 開始前：前置檢查

依序檢查，任何一項不符就停下來告訴使用者：

1. 專案根目錄有 `pom.xml` 與 `mvnw`。沒有 `mvnw` → 請使用者加入 Maven Wrapper（本 skill 只透過 `./mvnw` 執行）。
2. `pom.xml` 的 Spring Boot 版本為 4.x（parent 或 BOM）。3.x 以下 → 不支援，停止。
3. 功能有 `@RestController`。沒有（例如是 Batch Job）→ 告知使用者改用 `integration-test-gen-batch`，停止。
4. 讀取 [references/spring-boot-4.md](references/spring-boot-4.md)、[references/oracle.md](references/oracle.md)、[references/test-design.md](references/test-design.md)、[references/traceability.md](references/traceability.md)。偵測到外部 HTTP 呼叫時讀 [references/wiremock.md](references/wiremock.md)。（oracle.md 中「Spring Batch metadata 表」一節本 skill 不適用。）

## 判斷輸入模式

| 模式 | 條件 | 預期結果的依據 |
|---|---|---|
| `spec` | 只依規格書 | 規格書 |
| `code` | 沒有規格書 | 現有程式行為（特徵測試：**通過不代表正確**） |
| `both` | 規格書與程式碼都要參考、比對 | 規格書；不一致處列入差異清單由使用者裁決 |

- `--spec` 指定或使用者提到規格書 → 有規格。未指定時，在 `docs/`、`spec/`、專案根目錄找檔名含功能名稱的 `.md/.txt/.docx/.pdf/.xlsx`；找到多個或不確定時問使用者。
- 使用者明確要求「比對」或同時指定 `--spec` 與 `--src` → `both`。只給規格書 → `spec`。
- `spec` 模式下專案已有實作時：仍要讀程式碼，但**只用於接線**（package、URL、Entity 對應、安全設定、外部呼叫的 property 名稱），**絕不從程式碼推導預期結果**，也**不列差異清單**——不一致會在階段三以疑似缺陷呈現。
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
| `{{BASE_PACKAGE}}` | `@SpringBootApplication` 類別所在 package | `com.example.order` |
| `{{FEATURE_PACKAGE}}` | 該功能 **Controller 所在 package**（IT 類別放這裡） | `com.example.order.api` |
| `{{feature}}` | 功能名稱 kebab-case（檔名、目錄）；未指定時取 Controller 名稱去掉 `Controller` 字尾 | `order`、`member-point` |
| `{{Feature}}` | `{{feature}}` 的 PascalCase（類別名 `<Feature>IT`） | `Order`、`MemberPoint` |
| `{{FEATURE}}` | `{{feature}}` 轉大寫、**保留連字號**（案例 ID） | `ORDER`、`MEMBER-POINT` |
| `{{FEATURE_TITLE}}` | 中文功能名稱 | `訂單` |
| `{{MODE}}` | `spec` / `code` / `both` | |
| `{{SERVICE_CONST}}` | 外部服務的 WireMockServer 常數名 | `INVENTORY` |
| `{{SERVICE_BASE_URL_PROPERTY}}` | 該服務 base-url 的 property | `inventory.base-url` |
| `{{JWT_SECRET_PROPERTY}}` | JwtDecoder 讀取金鑰的 property | `security.jwt.secret` |

模板中的範例方法（`/api/xxx`、`XXX` 表格）全部要換成實際案例，不可遺留。

**區段標記**：`AbstractIntegrationTest.java`、`application-it.yml`、`pom-snippet.xml` 中以 `[API]`、`[BATCH]`、`[EXTERNAL]`、`[JPA]`、`[JWT]` 標示的區段：
- 行尾標記（`// [X]`）表示該行屬於 X；`[X] begin` 與 `[X] end` 之間的整段屬於 X（import 行也有標記）。
- 本 skill 保留 `[API]`；有外部 HTTP 呼叫保留 `[EXTERNAL]`；有 JPA 保留 `[JPA]`；有 JWT 保留 `[JWT]`。`[BATCH]` 只在**既有** base class 已含批次區段時保留（由 integration-test-gen-batch 建立）。
- 不適用的區段整段刪除；保留的區段刪掉標記註解本身；模板開頭的 `TEMPLATE` 說明註解也刪掉。

## 階段一：分析（結束時停下來確認）

### 1-1 蒐集事實

- **API 介面**：endpoint、HTTP method、request/response 欄位、驗證規則、錯誤碼。
- **商業規則與狀態**：狀態機、前置條件、計算規則、檢查順序。
- **資料層**：涉及的 Entity/表格、FK 關係、sequence、唯一鍵、欄位型別與長度。
- **安全**：讀 `SecurityFilterChain`、`JwtDecoder` 設定，找出每個 endpoint 需要的 scope/role。規則見 spring-boot-4.md「認證」。
- **外部依賴**：`RestClient`/`WebClient`/`@HttpExchange`/`RestTemplate` 呼叫、base-url property 名稱、回應格式、錯誤處理分支（404、5xx、I/O 例外）、是否設定 timeout。
- **既有測試慣例**：`src/test` 下是否已有 `AbstractIntegrationTest`、`*IT.java`、`application-it.yml`、`db/schema.sql`、`TestJwt`、`ItMatchers`。**已有就沿用，不要重新產生**，只補上缺少的區段：
  - 既有 base class 由 integration-test-gen-batch 建立（`webEnvironment = NONE`、沒有 `[API]` 區段）→ 改為 `RANDOM_PORT` 並補上 `[API]` 區段與 rest-assured 依賴，保留 `[BATCH]` 區段，並在確認點列出這項修改。
  - 既有的 IT 用了別的 HTTP 用戶端（MockMvc、RestTestClient）→ 新測試沿用它。
  - 既有 base class 用 `@RegisterExtension WireMockExtension` → 在確認點提出改為 singleton（見 wiremock.md）。
- **無法推導的 Oracle 物件**：預存程序（`@Procedure`、`SimpleJdbcCall`、`{call ...}`）、PL/SQL package、view、trigger、DB link、native query 中引用但無 Entity 的表格 → 列入「需提供 DDL」清單。

### 1-2 設計測試案例

依 [references/test-design.md](references/test-design.md) 的方法設計，每個案例要有優先級、類型、來源依據。

### 1-3 準備變更提案與發現

- **Schema**：依 [references/oracle.md](references/oracle.md) 推導 `src/test/resources/db/schema.sql` 的新增或修改內容（合併，不覆蓋）。
- **pom.xml**：比對 [assets/templates/pom-snippet.xml](assets/templates/pom-snippet.xml)，列出缺少的依賴與外掛。
- **差異清單**（僅 `both`）：規格與程式**都有定義但不一致**的項目。每項寫出 規格內容 / 程式行為 / 位置（規格章節 + `檔案:行號`）/ 影響的案例 ID。
- **規格缺口**（`spec`、`both`）：規格沒定義、定義模糊、或規格內自相矛盾、或規格要求在技術上無法斷言的項目（例如規格說「所有錯誤都回 `{code,message}`」但 401 由框架產生空 body）。列入「風險與待確認事項」，不設計會失敗的斷言，除非使用者裁決要測。
- **風險**：無 timeout、未處理的外部回應格式、VARCHAR2 BYTE/CHAR 未知等（見 test-design.md「不要做的事」）。
- **重複執行**：`docs/test-cases/<feature>.md` 已存在時，依 [references/traceability.md](references/traceability.md) 的合併規則計算變更摘要。

### 1-4 寫出草稿並停下來

把案例寫進 `docs/test-cases/<feature>.md`（狀態：`草稿`，格式見 [assets/templates/test-cases.md](assets/templates/test-cases.md)），然後在對話中呈現確認點。依模式取捨區塊（`[僅 both]` 等標記不要照抄出來）：

```
## 階段一確認點：<feature>（模式：<spec|code|both>）

[僅 code] ⚠️ 本模式的預期結果依「現有程式行為」產生，測試通過不代表行為正確。

測試案例：共 N 個（P0: a, P1: b, P2: c）→ 詳見 docs/test-cases/<feature>.md
  <精簡表格：ID | 標題 | 優先級 | 類型>

[僅 both] 差異清單（請逐項決定以哪邊為準，未回覆者以規格為準）：
  D1. <項目>：規格 <內容>（<規格檔> §<章節>）／程式 <行為>（<檔案>.java:<行>）→ 影響 <案例 ID>

[spec/both] 規格缺口：
  G1. <說明> → 處理方式：列為風險，不設計案例

[僅 code] 可疑的現有行為（測試會依現有行為通過，請判斷是否為缺陷）：
  S1. <行為>（<檔案>.java:<行>）→ <案例 ID>

認證方式：<例：HS256 共享金鑰，測試金鑰覆寫 security.jwt.secret>
外部依賴：<服務> → WireMock（property <name>）；已處理的分支：<404/5xx/...>
取決於推導約束的案例：<案例 ID>：結果取決於推導的 <約束>，正式環境若無此約束，症狀將是 <…>

需提供 DDL（未提供者相關案例將標 @Disabled）：
  - <物件名>（<檔案>.java:<行> 呼叫）→ 影響 <案例 ID>

pom.xml 將新增：<依賴清單>
schema.sql 將新增／修改：<表格、sequence>（推導自 <來源>，請與正式環境 DDL 核對）
既有測試基礎設施的修改：<例如 base class 改為 RANDOM_PORT 並加入 [API] 區段>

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
   - `TestJwt.java` ← [模板](assets/templates/TestJwt.java)（有 JWT 才需要）
   - `TestData.java` ← [模板](assets/templates/TestData.java)
   - `ItMatchers.java` ← [模板](assets/templates/ItMatchers.java)
   - `src/test/resources/application-it.yml` ← [模板](assets/templates/application-it.yml)（JWT 金鑰值必須與 `TestJwt.SECRET_BASE64` 相同）
   - `src/test/resources/db/schema.sql`（合併）；使用者提供的 DDL 放 `db/schema-extra.sql`
4. 測試資料 `src/test/resources/testdata/<feature>/`：
   - `cleanup.sql`：依 FK 反向順序 `DELETE`
   - `seed.sql`：共用前置資料；只有個別案例需要的資料放 `tc<NNN>-seed.sql`
   - `json/tc<NNN>-request.json`、`json/tc<NNN>-response.json`（預期回應只放穩定欄位：不放 id、時間戳、金額）
   - `wiremock/<service>-<情境>.json`（外部服務回應 body）
   - 資料規則見 [references/oracle.md](references/oracle.md)「測試資料」；身分證字號用 `python3 -I <skill目錄>/scripts/gen_tw_id.py <數量> --seed <固定值>` 產生，**不要自己心算檢核碼**。
5. 測試類別 `<Feature>IT.java` ← [FeatureIT.java](assets/templates/FeatureIT.java)：
   - 一個案例一個 `@Test` 方法，依 endpoint 用 `@Nested` 分組；命名與 `@DisplayName` 依 [references/traceability.md](references/traceability.md)。
   - **WireMock 方法逐一 static import，不用 `WireMock.*`**；用到 JSONAssert 的方法宣告 `throws Exception`；回應中的金額用 `decimal("…")`，DB 金額用 `isEqualByComparingTo`。
   - 缺 DDL 的案例：`@Disabled("缺少 DDL：<物件名>")`。
   - 依規格寫、且已知與程式不符（差異以規格為準）的案例：照規格寫斷言，不要遷就程式。

## 階段三：執行與修正（不中途停下）

1. `docker info` 確認 Docker 可用；不可用 → 停下來請使用者啟動 Docker，產出保留。
2. 執行：`./mvnw -B verify -Dit.test=<Feature>IT -Dtest=NONE -Dsurefire.failIfNoSpecifiedTests=false`（log 導到 `target/itg-run-<n>.log`）
3. 依失敗類型處理：

| 失敗類型 | 判斷 | 處理 |
|---|---|---|
| 編譯錯誤 | `COMPILATION ERROR` | 修測試程式 |
| 容器啟動逾時 | `Timed out waiting for ...`、`Container startup failed` | 檢查 `docker info` 記憶體，等 1～2 分鐘後重跑；**不修改程式、不算修正輪數**；重試 3 次仍失敗 → 停下來回報 |
| 環境／設定錯誤 | context 起不來、`Schema-validation`、SQL 腳本錯、WireMock `Request was not matched`、**多個案例同時出現外部服務 503 / connection refused**（WireMock 生命週期問題）、外部 POST 得到 `RST_STREAM`（見 wiremock.md） | 修 schema.sql / 測試資料 / 設定 / stub / base class |
| 斷言失敗，依規格的案例（`spec`、`both`） | 實際回應與規格預期不同 | **不改斷言**。列為「疑似缺陷」，記錄預期 vs 實際 |
| 斷言失敗，`code` 模式或已裁決以程式為準 | 測試沒正確描述現有行為 | 修測試 |
| 已設計的案例意外得到 500（如 ORA-12899） | 回應為 5xx 且非預期 | 任何模式一律列為疑似缺陷，不把 500 寫成預期值 |

- 區分「測試寫錯」與「真的缺陷」時要讀 log 確認根因；例如 404 可能是 URL 寫錯，也可能是程式缺陷——先核對規格與 Controller mapping。懷疑是環境問題時，單獨跑一個 `@Nested` 類別（`-Dit.test='<Feature>IT$<Nested>'`）比對。
- **修正輪數上限 5 輪**：每次「修改了程式或資料後重跑」算一輪；容器逾時的純重試不算。
4. 疑似缺陷的案例：保留正確斷言，測試會是紅燈。**不要**加 `@Disabled` 隱藏它。
5. 5 輪後仍有非缺陷類失敗 → 停止修正，在報告中列出未解決項目與最後的錯誤訊息。

## 最終報告

1. 回填 `docs/test-cases/<feature>.md`：每個案例的「執行結果」（✅ 通過 / ❌ 疑似缺陷 / ⏸ 停用 / ⚠️ 未解決）、文件狀態改為 `已執行`、補上「疑似缺陷」與「風險與待確認事項」。
2. 在對話中輸出摘要：
   - 模式（`code` 模式加註「通過不代表正確」）、endpoint 清單、案例數、通過/失敗/停用數
   - 修正輪數、最後一次執行的完整 `./mvnw` 指令（方便使用者重跑）
   - 疑似缺陷清單（預期 vs 實際、建議修正位置 `檔案:行號`；一個缺陷一個 ID，列出所有受影響案例）
   - `code` 模式：可疑的現有行為
   - 規格缺口與風險
   - 修改與新增的檔案清單
   - 使用者後續事項：核對 schema.sql（含推導的約束）、提供 DDL、確認 BYTE/CHAR；可在 `~/.testcontainers.properties` 加 `testcontainers.reuse.enable=true` 加速本機執行（但同時跑多個專案時會共用容器，見 oracle.md）

## 語言

文件、`@DisplayName`、報告用繁體中文；類別、方法、變數、檔名用英文。
