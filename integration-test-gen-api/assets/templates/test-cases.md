# {{FEATURE_TITLE}} 整合測試案例

<!-- 依模式取捨：code 模式「規格」寫「無」、刪除「差異清單」；spec 模式刪除「差異清單」；「可疑的現有行為」僅 code 模式。
     空章節寫「無」，不要刪標題以外的結構。 -->

| 項目 | 內容 |
|---|---|
| 功能 | {{feature}} |
| 測試目標 | `<endpoint 清單，例如 POST /api/orders、GET /api/orders/{id}>` |
| 模式 | spec / code / both（code 模式加註：預期結果依現有程式行為，通過不代表正確） |
| 來源 | 規格：`docs/spec/xxx.md`（版本/修改日期）或「無」；程式：`com.example.xxx` |
| 共用前置資料 | `seed.sql`：<摘要，例如 客戶 900001 啟用、900002 停用；訂單 900101 SHIPPED> |
| 測試類別 | `src/test/java/.../{{Feature}}IT.java` |
| 測試資料 | `src/test/resources/testdata/{{feature}}/` |
| 狀態 | 草稿 / 已確認 / 已執行 |
| 最後更新 | YYYY-MM-DD |

## 案例總覽

| 案例 ID | 標題 | 優先級 | 類型 | 執行結果 |
|---|---|---|---|---|
| TC-{{FEATURE}}-001 | 正常建立訂單 | P0 | 正向 | ✅ |
| TC-{{FEATURE}}-002 | 數量為 100（超過上限 99） | P1 | 邊界 | ❌ BUG-{{FEATURE}}-1 |

執行結果圖例：✅ 通過、❌ 疑似缺陷、⏸ 停用（缺 DDL 等）、⚠️ 未解決的測試問題、⛔ 已廢棄、— 未產生（優先級篩選）、空白 尚未執行

## 案例明細

### TC-{{FEATURE}}-001 正常建立訂單

- **優先級**：P0
- **類型**：正向
- **來源依據**：order-spec.md §2.2；OrderService.java:30
- **測試方法**：`tc001_createOrder_withValidRequest_returns201`
- **前置條件與資料**：
  - DB：`seed.sql`（客戶 900001 啟用中）
  - 外部服務：庫存 ABC-0001 可用 10、單價 120.00（`wiremock/inventory-abc-0001-available-10.json`）
  - Request：`json/tc001-request.json`
- **步驟**：
  1. 以 `orders:write` token 呼叫 `POST /api/orders`
- **預期結果**：
  - HTTP 201，`Location: /api/orders/{id}`
  - 回應：status=CREATED、totalAmount=240.00（`json/tc001-response.json`）
  - DB：PURCHASE_ORDER 新增一筆，STATUS=CREATED
- **預期值計算**：totalAmount = 120.00 × 2 = 240.00（有計算的案例才寫）
- **執行結果**：✅ 通過
- **備註**：


## 差異清單

（僅 both 模式）

| ID | 項目 | 規格 | 程式 | 位置 | 裁決 | 影響案例 |
|---|---|---|---|---|---|---|
| D1 | quantity 上限 | 1～99 | `@Max(100)` | order-spec.md §2.1、OrderDtos.java:27 | 以規格為準 | TC-{{FEATURE}}-002 |

「裁決」欄於階段二依使用者回覆填入（未回覆者填「以規格為準（預設）」）。

## 疑似缺陷

一個缺陷一個 ID；同一缺陷影響多個案例時全部列出。

| ID | 案例 | 預期 | 實際 | 可能原因 / 建議修正位置 |
|---|---|---|---|---|
| BUG-{{FEATURE}}-1 | TC-{{FEATURE}}-002 | 400 VALIDATION_FAILED | 201 | OrderDtos.java:27 `@Max(100)` 應為 99 |

## 可疑的現有行為

（僅 code 模式：測試依現有行為通過，但行為看起來可能不符業務需求，請確認）

| ID | 案例 | 現有行為 | 疑慮 | 位置 |
|---|---|---|---|---|
| S1 | TC-{{FEATURE}}-020 | 重複送出相同請求會建立兩筆訂單 | 是否應有冪等鍵 | OrderService.java:30 |

## 風險與待確認事項

| ID | 類別 | 說明 | 建議 |
|---|---|---|---|
| G1 | 規格缺口 | 規格要求所有錯誤回 `{code,message}`，但 401/403 由框架產生空 body | 請確認規格意圖 |
| R1 | 風險 | schema.sql 為推導產生，VARCHAR2 BYTE/CHAR 語意未確認 | 與正式環境 DDL 核對 |

## 變更紀錄

| 日期 | 模式 | 來源版本 | 變更摘要 |
|---|---|---|---|
| YYYY-MM-DD | both | spec v1.2 | 初版：新增 N |
