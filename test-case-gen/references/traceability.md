# 追溯 ID 與合併規則

## 命名

| 項目 | 規則 | 範例 |
|---|---|---|
| 功能名稱 | kebab-case（使用者給的名稱或 Job/Controller 名稱去掉 `Job`/`Controller` 字尾） | `order`、`daily-settlement` |
| 案例 ID | `TC-<FEATURE>-<NNN>`，`<FEATURE>` 為功能名稱轉大寫、**保留連字號**，三位數流水號 | `TC-ORDER-001`、`TC-DAILY-SETTLEMENT-001` |
| 測試方法 | `tc<NNN>_<動作>_<條件>_<預期>`，lowerCamelCase 片段以 `_` 分隔 | `tc001_createOrder_whenStockInsufficient_returns409` |
| DisplayName | `[<案例 ID>] <中文標題>` | `@DisplayName("[TC-ORDER-001] 庫存不足時建立訂單應回傳 409")` |
| 測試類別 | `<Feature>IT`，`<Feature>` 為功能名稱的 PascalCase（API 與 Batch 同一規則，不另加 `Job` 字尾） | `OrderIT`、`DailySettlementIT` |
| 批次測試方法 | `tc<NNN>_<jobName>_<條件>_<預期>` | `tc005_dailySettlementJob_withSixInvalidLines_fails` |
| 批次檔案 | `tc<NNN>-input.csv`、`tc<NNN>-expected-<輸出名>.csv` | `tc005-expected-error.csv` |
| 資料檔 | `tc<NNN>-request.json`、`tc<NNN>-response.json`、`tc<NNN>-seed.sql` | |
| 差異項目 | `D<n>` | `D1` |
| 疑似缺陷 | `BUG-<FEATURE>-<n>`；**一個缺陷一個 ID**，同一缺陷影響多個案例時列出所有案例 | `BUG-ORDER-1`（TC-ORDER-009、TC-ORDER-010） |
| 規格缺口 / 風險 / 可疑行為 | `G<n>` / `R<n>` / `S<n>` | `G1` |

## 來源依據寫法

- 規格書：`<檔名> §<章節>`，例如 `order-spec.md §2.1`；docx/PDF 加頁碼：`order-spec.pdf p.5 §2.1`
- xlsx 規格：`<檔名> <工作表名>!<儲存格或列號>`，例如 `order-fields.xlsx 欄位定義!B5`
- 程式碼：`<檔名>:<行號>`，例如 `OrderService.java:52`
- `both` 模式兩個都寫：`order-spec.md §4；OrderService.java:58`

## 重複執行時的合併規則

`docs/test-cases/<feature>.md` 已存在時：

1. **讀取既有文件**，以案例 ID 為鍵建立對照。
2. **比對來源**：對每個既有案例，檢查它的來源依據在新版規格/程式中是否仍存在、內容是否改變。
3. 分類：

| 情況 | 處理 |
|---|---|
| 來源未變 | 保留原文（**包含使用者手動修改過的文字**），不重寫 |
| 來源內容改變 | 更新案例內容，在確認點列為「修改」並顯示前後差異 |
| 來源已刪除 | 案例標題前加 `[已廢棄]`，執行結果改為 `⛔ 已廢棄`；測試方法加 `@Disabled("已廢棄：<原因>")`，**不刪除** |
| 新增的規則/路徑 | 新案例，編號接續目前最大號（廢棄的號碼不重用） |

4. 測試程式碼同理：既有方法若對應的案例未變，不改動其內容（使用者可能手動修過）。
5. 確認點顯示變更摘要：`新增 N／修改 N／廢棄 N／不變 N`。
6. 在文件的「變更紀錄」章節追加一列：日期、模式、來源版本、變更摘要。

### 文件由另一個 skill 產生時

test-case-gen 與 integration-test-gen-api/batch 共用同一份 `docs/test-cases/<feature>.md`。既有文件由另一個 skill 產生時，上面的合併規則照用，另外：

- **補上**本 skill 模板有、既有文件沒有的欄位（例如「測試方法」「測試類別」「測試資料」）不算「修改」，案例仍計為「不變」；確認點另列「補上欄位：<欄位清單>」。
- 既有文件有、本 skill 模板沒有的欄位或標頭列（例如「執行環境」「執行結果」中 QA 填的內容）**原樣保留**，不要刪除或改寫。
- 案例文字未變但實作方式不同時（例如手動步驟「把 base-url 指到無效位址」在自動測試以 WireMock fault 達成），不改案例文字，在該案例「備註」補一句實作方式。
- 「狀態」依本 skill 自己的流程設定（例如 integration-test-gen 階段一改為 `草稿`、執行後改為 `已執行`）。
