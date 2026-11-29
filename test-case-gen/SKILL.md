---
name: test-case-gen
description: 為 REST API 或 Spring Batch Job 產生測試案例文件（Markdown，給 QA 手動執行與開發者 review），不產生測試程式碼。來源可為規格書（Markdown/文字/docx/PDF/xlsx）、Java 程式碼或兩者；code 模式標示「依程式推導」並列出可疑行為，both 模式以規格為準並列出規格與實作差異。分析→使用者確認→寫出文件。Use when the user wants test cases / 測試案例 / QA 測試案例 / 手動測試案例 / 測試案例文件 written from a spec or Java code without test code, e.g. 「產生訂單 API 的測試案例」「依規格書列出批次的測試案例」「幫 QA 寫測試案例」「write test cases for the order API」, or invokes /test-case-gen. To generate integration test code (JUnit, test data) use integration-test-gen-api or integration-test-gen-batch instead.
---

# test-case-gen

針對一個功能（一組 REST endpoint 或一個 Spring Batch Job）產生**測試案例文件** `docs/test-cases/<feature>.md`。

- 讀者：QA（照著手動執行）、開發者（review 測試範圍）、integration-test-gen-api/batch（之後產生測試程式碼時沿用這份文件與案例 ID）。
- **只產生文件**：不寫測試程式碼、不產生 SQL/JSON/輸入檔、不執行任何測試。
- 文件結構與 ID 規則和 integration-test-gen-* 相同，讓它們能接手。

使用者要的是測試程式碼時，請他改用 `integration-test-gen-api`（REST）或 `integration-test-gen-batch`（批次）。

以下 `<skill目錄>` 指本檔案所在目錄。

## 呼叫方式

```
/test-case-gen <功能名稱> [--spec <路徑>] [--code <路徑、package 或類別名>] [--type api|batch]
```

也接受自然語言（「依 docs/spec/order.docx 產生訂單 API 的測試案例」），從語句中解析出相同的參數。

- `<功能名稱>`：用於檔名與案例 ID，命名規則見 [references/traceability.md](references/traceability.md)。給的是 Job 名稱或 Controller 名稱時，去掉 `Job`/`Controller` 字尾轉 kebab-case。
- **每次只處理一個功能。** 使用者要求「整份規格」或「所有 API」時，列出候選清單（規格章節、Controller、Job）請他挑一個。
- 沒有 `--priority`：所有案例都寫出來，優先級只是欄位。

## 開始前

1. 讀取 [references/traceability.md](references/traceability.md)、[references/design-notes.md](references/design-notes.md)。類型確定後讀 [references/test-design-api.md](references/test-design-api.md) 或 [references/test-design-batch.md](references/test-design-batch.md)。
   - 這兩份 test-design 與 traceability 和 integration-test-gen-* **共用、不可修改**。其中提到的 `spring-boot-4.md`、`wiremock.md`、`spring-batch.md`、`oracle.md` 改看 design-notes.md 的同名章節。
   - 其中只跟程式碼有關的內容（測試方法命名、`@Disabled`、`--priority`、斷言寫法、資料檔命名）本 skill 不適用，忽略即可；案例 ID、D/G/R/S 編號、來源依據寫法、合併規則照用。
2. **找來源**：
   - 有 `--spec` / `--code` 就用指定的。只給 `--spec` → 不找程式（spec 模式）；只給 `--code` → 不找規格（code 模式）。
   - `--code` 給的是 package 或類別時，**沿著呼叫追到其他 package**：Service、Repository/Entity（欄位長度、唯一鍵）、外部服務 client、`SecurityConfig`、`@RestControllerAdvice`、Job 設定與 listener、`application*.yml`。來源列寫出實際讀過的主要類別。
   - 只有功能名稱時：在 `docs/`、`spec/`、目前目錄找檔名含功能名稱的 `.md/.txt/.docx/.pdf/.xlsx`；在專案中找對應的 `@RestController` 或 `JobBuilder("<jobName>", ...)`。把找到的來源列出來請使用者確認（這一步可以和確認點合併，但來源有多個候選或完全找不到時要先問）。
3. **需要程式碼時（code、both）**：目前目錄或其上層要有 `pom.xml`；找不到 → 請使用者切到專案目錄或提供 `--code` 路徑。spec 模式不需要 Java 專案，文件寫到目前目錄下的 `docs/test-cases/<feature>.md`。

## 判斷模式

| 模式 | 條件 | 預期結果的依據 |
|---|---|---|
| `spec` | 只有規格書 | 規格書。**不讀程式碼** |
| `code` | 只有程式碼 | 現有程式行為，每個案例標「依程式推導，待確認」 |
| `both` | 規格書與程式碼都有 | 規格書；與程式不一致處列入差異清單 |

- 自動搜尋時兩者都找到 → 預設 `both`，在來源確認時讓使用者可以改。
- 模式一定要寫在文件開頭與確認點、最終回報中。

## 判斷類型

- `--type` 有指定就用它。
- 程式：有 `@RestController` → `api`；有 `Job` bean（`JobBuilder`）→ `batch`。
- 規格：描述 HTTP method/URL/request/response → `api`；描述輸入檔、排程、Step、批次參數 → `batch`。
- 判斷不出來或兩者都有（例如「API 觸發批次」）→ 問使用者這次要以哪一種為主。

## 讀取規格書

- `.md` / `.txt`：直接 Read。
- `.pdf`：用 Read 工具（大於 10 頁要分段用 `pages` 參數），流程圖與表格圖片要一併看。
- `.docx`：`python3 -I <skill目錄>/scripts/docx_to_text.py <檔案>`。內嵌圖片顯示為 `[圖片]`；流程圖對案例設計重要時，請使用者另存 PDF 提供。
- `.xlsx`：`python3 -I <skill目錄>/scripts/xlsx_to_text.py <檔案>`（`--sheet <名稱>` 只轉一個工作表）。每個工作表一張表格；合併儲存格的值在範圍左上角；公式只取快取值；不含圖片與註解。來源依據寫成 `<檔名> <工作表名>!<儲存格或列號>`，例如 `order-fields.xlsx 欄位定義!B5`。

## 階段一：分析（結束時停下來確認）

### 1-1 蒐集事實

**API**：
- endpoint、HTTP method、request/response 欄位、驗證規則（必填、長度、格式、範圍）、錯誤碼與對應狀態碼。
- 商業規則：狀態機、前置條件、計算規則、檢查順序（兩個條件同時不滿足時回哪個錯誤）。
- 資料：涉及的表格、關鍵欄位與長度（可存中文的欄位要記下）、唯一鍵。
- 安全：見 design-notes.md「必備的安全案例」。
- 外部依賴：呼叫哪些外部服務、每個錯誤分支怎麼處理、是否有 timeout。

**Batch**：
- 見 design-notes.md「spring-batch.md『偵測』」：Job/Step 流程、chunk 大小、skip/retry 規則與上限、參數（必填、identifying）、輸入/輸出檔（目錄、檔名規則、編碼、分隔符號、標題列、footer）、錯誤檔、DB 讀寫、外部通知、重跑與 restart 語意、排程。

code 與 both 模式要記下每條規則的程式位置（`檔案:行號`）；spec 與 both 模式記下規格出處（章節、頁碼、工作表儲存格）。

### 1-2 設計測試案例

- 依 test-design-api.md / test-design-batch.md 的方法設計，加上 design-notes.md 的補充規則。每個案例要有優先級、類型、來源依據。
- **輸入值與前置資料寫具體值**：客戶 900001（ACTIVE）、quantity=100、productCode=`ABC-0001`。測試資料的 ID（含「不存在」用的 ID）用 900000 以上，避免和既有資料衝突；由 sequence 產生的 ID 寫「{新訂單 id}」，不寫固定值。
  - 長度邊界字串**一律用腳本產生並驗算**，不要手打：`python3 -c "s='測'*100; print(len(s), len(s.encode())); print(s)"`。文件中可寫「`測` × 100（100 字、300 bytes）」再附上實際字串。
  - 身分證字號用 `python3 -I <skill目錄>/scripts/gen_tw_id.py <數量> --seed <固定值>` 產生，**不要自己編或心算檢核碼**。
  - 「共用前置資料」寫在文件開頭；各案例的前置條件寫「共用前置資料」加上本案例額外或不同的資料，不必重複整份。
  - API：request body 直接用 JSON 片段寫在步驟中；預期結果寫狀態碼、關鍵回應欄位、DB 變化（表格、欄位、值）。
  - 框架產生、會隨語系或版本變動的文字（Bean Validation 預設訊息、Spring 錯誤頁）只寫錯誤代碼與關鍵字（例如「code=VALIDATION_FAILED，message 含 quantity」），不寫完整句子。
  - 「DB 沒有新增/沒有變更」這類預期，寫成 QA 做得到的方式：步驟前先查詢並記下（例如「查 PURCHASE_ORDER WHERE CUSTOMER_ID=900001 的筆數」），預期結果寫「筆數與執行前相同」。
  - Batch：輸入檔用小表格列出內容（每個案例只列它需要的幾筆）；預期結果寫 BatchStatus、各 Step 的 read/write/skip、DB 變化、輸出檔/錯誤檔的預期內容、外部服務收到的內容。
- **不寫執行指令**：不附 curl、不附 `java -jar` 啟動指令。步驟寫「呼叫 `POST /api/orders`」「以參數 `businessDate=2026-11-21` 啟動 `dailySettlementJob`」；環境細節留給 QA 填在文件開頭的「執行環境」。
- 有計算的預期值，寫出「預期值計算」一行。
- **code 模式**：每個案例的「來源依據」後面加註「（依程式推導，待確認）」。現有行為看起來像缺陷時（例如重複送出產生重複資料、資料被默默丟棄（含 INNER JOIN 漏資料）、未驗證的欄位被接受、例外被吞掉、邊界值寫錯）：預期結果仍寫現有行為，並列入「可疑的現有行為」S 清單。**不要腦補程式沒有實作的規則。**
  - 框架的預設行為（例如外部 5xx 使 Job `FAILED`、相同參數重跑已完成 Job 被拒、Spring Security 回 401）算「程式有定義」，可以設計案例。
  - 結果取決於環境而不是程式的（例如 DB 的 BYTE/CHAR 長度語意、DB 精度未知）→ 列 R，不列 S。
- **both 模式**：預期結果一律依規格。規格與程式**都有定義但不一致**的項目列入差異清單 D，在影響的案例備註寫「與程式不一致，見 D1」。
- **spec 與 both 模式**：規格沒定義、或預期值不唯一的情境 → 列為規格缺口 G，不設計案例。但要區分：
  - 規則本身明確、只是兩條規則的**檢查順序或適用範圍**有歧義（例如欄位規則說回 400、處理流程說回 422）→ 各錯誤碼仍依較具體的條文設計案例，另列 G 說明歧義，並在案例備註「見 G1」。不要因此丟掉規格明確定義的錯誤碼。
  - 案例的預期值**部分**有定義（例如狀態碼有定義、回應 body 沒定義）→ 設計案例只寫有定義的部分，沒定義的部分列 G。401/403 只寫狀態碼即屬此類。
- 規格和程式都沒定義的情境（例如外部服務無 timeout、外部回應格式錯誤）→ 列為風險 R，不設計案例。
- 「風險與待確認事項」的「類別」只用三種：`規格缺口`（G，僅 spec/both）、`風險`（R）、`待確認`（R，需要使用者或 DBA 提供資訊，例如正式環境設定）。
- 「類型」只用 test-design 列出的值；決策表、檢查順序案例依結果選 `正向`/`負向`，並在備註寫「決策表」「檢查順序」。
- 邊界的「剛好等於」一定要有案例：chunk 大小剛好（只驗證資料完整）與 +1、skip 上限剛好與 +1、日期剛好等於營業日、庫存剛好等於數量。可以合併進同一個邊界案例，但預期結果要逐一列出每個值的結果。

### 1-3 重複執行（文件已存在）

`docs/test-cases/<feature>.md` 已存在時，依 traceability.md「重複執行時的合併規則」處理，並在確認點顯示 `新增 N／修改 N／廢棄 N／不變 N`。另外：

- 既有文件若由 integration-test-gen-* 產生或接手過（有「測試方法」「測試類別」「測試資料」等欄位），這些欄位與它們的值**原樣保留**，不要刪除、不要改寫。
- 「執行結果」欄（總覽與明細）、「疑似缺陷」章節、QA 填寫的「執行環境」**保留原值**；只有被修改的案例，在備註加「YYYY-MM-DD 案例已修改，需重新執行」。
- 廢棄案例：標題前加 `[已廢棄]`、執行結果改為 `⛔ 已廢棄`，不刪除；新案例編號接續最大號。
- 既有文件的模式與這次不同時（例如上次 code、這次 both），在確認點提醒，並在變更紀錄寫明。

### 1-4 確認點（停下來）

**這個階段不寫檔案。** 在對話中呈現以下內容（依模式取捨區塊，`[僅 both]` 這類標記不要照抄；該模式不適用的區塊整段省略，適用但沒有內容的區塊寫「無」）。案例總覽用 Markdown 表格：

```
## 確認點：<feature>（類型：<api|batch>；模式：<spec|code|both>）

來源：規格 <檔案（版本/日期）>；程式 <package 或類別>
[僅 code] ⚠️ 預期結果依「現有程式行為」推導，請 QA 與 PM 確認是否符合需求。

規則清單（從來源整理出的可測規則，每條附出處）：
  1. quantity 必須 1～99（order-spec.md §2.1）
  2. ...

測試案例：共 N 個（P0: a, P1: b, P2: c）
  <精簡表格：ID | 標題 | 優先級 | 類型>
[重跑] 變更：新增 N／修改 N／廢棄 N／不變 N（列出修改與廢棄的案例與原因）

[僅 both] 差異清單（預設以規格為準，要改成以程式為準的請告訴我）：
  D1. <項目>：規格 <內容>（<出處>）／程式 <行為>（<檔案>.java:<行>）→ 影響 <案例 ID>

[僅 code] 可疑的現有行為：
  S1. <行為>（<檔案>.java:<行>）→ <案例 ID>

[spec/both] 規格缺口（不設計案例）：
  G1. <說明>

風險與待確認事項：
  R1. <說明>

請回覆：要新增/刪除/調整的案例、差異裁決，或「確認」開始寫文件。
```

**必須停在這裡等使用者回覆。** 使用者要求調整時，修改後再呈現一次精簡版（只列有變動的部分），直到使用者確認。

## 階段二：寫出文件（不中途停下）

1. 依 [assets/templates/test-cases.md](assets/templates/test-cases.md) 寫出 `docs/test-cases/<feature>.md`（目錄不存在就建立）：
   - 依類型保留 `[API]` 或 `[BATCH]` 段落，依模式取捨章節（見模板開頭註解），刪除模板註解與所有範例內容。
   - 狀態：`已確認`；最後更新：今天日期。
   - 案例明細的順序與總覽相同，每個案例一個 `###` 標題（不另加分組標題，維持與 integration-test-gen-* 相同的結構）。編號順序：
     - API：依 endpoint 排列（每個 endpoint 內：正向 → 邊界 → 負向 → 外部依賴 → 狀態轉換），**認證 401 與授權 403 案例全部集中放在最後**。
     - Batch：參數 → 輸入檔 → 逐筆驗證與欄位邊界 → skip 上限 → chunk/寫入語意 → 彙總/計算 → 輸出檔 → 外部依賴 → 重跑/restart。
   - 套用使用者的裁決：差異改以程式為準的項目，案例預期改為程式行為，備註「依使用者裁決 D1 以程式為準」，差異清單的「裁決」欄填「以程式為準」；未回覆者填「以規格為準（預設）」。
   - 「疑似缺陷」章節保留空表（重跑時保留原內容）。
   - 「變更紀錄」追加一列。「來源版本」：規格寫版本或修改日期；程式寫 `git rev-parse --short HEAD` 的結果，不是 git 專案就寫「無」。
2. 重跑時依 1-3 的規則合併，**不要整份覆蓋**。
3. 寫完後自我檢查：
   - 每個總覽中的案例都有明細，ID 不重複、沒有跳號（廢棄號碼除外）。
   - 沒有遺留 `{{...}}`、模板註解、模板的範例內容（例如範例案例「正常建立訂單」的文字、範例 D1/S1/G1/R1 列），也沒有另一種類型的段落。引用規格原文中的 `XXX-9999` 這類格式說明不算遺留。
   - 每個案例都有具體的輸入值與可觀察的預期結果（沒有「應正確處理」「應回傳錯誤」這種無法判定的寫法）。
   - code 模式每個案例都有「依程式推導，待確認」；both 模式每個 D 都有對應的案例備註。

## 最終回報

在對話中輸出：

- 文件路徑、類型、模式（code 模式加註「預期結果依程式推導，待確認」）
- 案例數：依優先級（P0/P1/P2）與類型分別統計；重跑時加上 新增/修改/廢棄/不變
- 差異 D、可疑行為 S、規格缺口 G、風險 R 的數量，各列出最重要的前 3 項；該模式不適用的寫「不適用（<模式> 模式）」，適用但沒有的寫「0」
- 下一步：要產生測試程式碼可以接著執行 `/integration-test-gen-api <feature>` 或 `/integration-test-gen-batch <feature>`，它會沿用這份文件與案例 ID

## 語言

文件與回報用繁體中文；案例 ID、欄位名稱、程式名稱、HTTP method、狀態值（`COMPLETED`、`CREATED`）用英文原文。
