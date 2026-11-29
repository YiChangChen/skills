# {{FEATURE_TITLE}} 測試案例

<!-- TEMPLATE（產出時刪除本註解）
     - 依類型保留 [API] 或 [BATCH] 段落，另一種整段刪除；保留的段落刪掉標記本身（行尾的 `[API]`/`[BATCH]`，以及 `[API] begin`、`[BATCH] end` 這類註解行）。
     - 依模式取捨：code 模式「規格」寫「無」、刪除「差異清單」；spec 模式「程式」寫「無」、刪除「差異清單」與「可疑的現有行為」；both 模式刪除「可疑的現有行為」。
     - 空章節寫「無」，不要刪標題以外的結構。範例列（XXX、900001 等）全部換成實際內容。 -->

| 項目 | 內容 |
|---|---|
| 功能 | {{feature}} |
| 測試目標 | `<endpoint 清單，例如 POST /api/orders、GET /api/orders/{id}>` [API] |
| 測試目標 | `<jobName>`（<step1 → step2 → ...>）；參數：<key=說明> [BATCH] |
| 模式 | spec / code / both（code 模式加註：預期結果依現有程式行為推導，待確認） |
| 來源 | 規格：`docs/spec/xxx.md`（版本/修改日期）或「無」；程式：`com.example.xxx` 或「無」 |
| 共用前置資料 | <摘要，例如 客戶 900001 啟用、900002 停用；訂單 900101 SHIPPED> |
| 執行環境 | （QA 填寫：環境 URL、帳號/token 取得方式、DB 連線、批次啟動方式） |
| 狀態 | 草稿 / 已確認 |
| 最後更新 | YYYY-MM-DD |

## 案例總覽

| 案例 ID | 標題 | 優先級 | 類型 | 執行結果 |
|---|---|---|---|---|
| TC-{{FEATURE}}-001 | 正常建立訂單 | P0 | 正向 | |

執行結果圖例：✅ 通過、❌ 疑似缺陷、⏸ 停用（缺 DDL 等）、⚠️ 未解決的測試問題、⛔ 已廢棄、— 未產生（優先級篩選）、空白 尚未執行

## 案例明細

<!-- [API] begin -->
### TC-{{FEATURE}}-001 正常建立訂單

- **優先級**：P0
- **類型**：正向
- **來源依據**：order-spec.md §2.2；OrderService.java:30
- **前置條件與資料**：
  - DB：客戶 900001（STATUS=ACTIVE）
  - 外部服務：庫存系統對 ABC-0001 回應 可用 10、單價 120.00
  - 權限：具 `orders:write` scope 的 token
- **步驟**：
  1. 呼叫 `POST /api/orders`，body：
     ```json
     {"customerId": 900001, "items": [{"productCode": "ABC-0001", "quantity": 2}]}
     ```
- **預期結果**：
  - HTTP 201，標頭 `Location: /api/orders/{id}`
  - 回應：status=CREATED、totalAmount=240.00
  - DB：PURCHASE_ORDER 新增一筆，CUSTOMER_ID=900001、STATUS=CREATED
- **預期值計算**：totalAmount = 120.00 × 2 = 240.00（有計算的案例才寫）
- **執行結果**：
- **備註**：
<!-- [API] end -->

<!-- [BATCH] begin -->
### TC-{{FEATURE}}-001 全部有效資料應完成並產出結算檔

- **優先級**：P0
- **類型**：正向
- **來源依據**：daily-settlement-spec.md §2、§3；DailySettlementJobConfig.java:60
- **前置條件與資料**：
  - DB：客戶 900001 有 2 筆 SHIPPED 訂單（ABC-0001 × 2、XYZ-0002 × 1，出貨日 2026-11-21）
  - 輸入檔：`price-20261121.csv`（放在輸入目錄）

    | productCode | unitPrice | effectiveDate |
    |---|---|---|
    | ABC-0001 | 120.00 | 2026-11-21 |
    | XYZ-0002 | 99.50 | 2026-11-21 |

  - 外部服務：會計系統回應 200
- **步驟**：
  1. 以參數 `businessDate=2026-11-21` 啟動 `dailySettlementJob`
- **預期結果**：
  - Job `COMPLETED`；importPriceStep read=2、write=2、skip=0
  - DB：PRODUCT_PRICE 兩筆更新為新單價；DAILY_SETTLEMENT 新增 1 筆，TOTAL_AMOUNT=339.50
  - 輸出檔 `settlement-20261121.csv` 內容：

    ```
    customerId,orderCount,totalAmount
    900001,2,339.50
    TOTAL,2,339.50
    ```

  - 會計系統收到 businessDate=2026-11-21、customerCount=1、totalAmount=339.50
- **預期值計算**：totalAmount = 2 × 120.00 + 1 × 99.50 = 339.50（有計算的案例才寫）
- **執行結果**：
- **備註**：
<!-- [BATCH] end -->

## 差異清單

（僅 both 模式：規格與程式都有定義但不一致。案例預期結果以規格為準。）

| ID | 項目 | 規格 | 程式 | 位置 | 裁決 | 影響案例 |
|---|---|---|---|---|---|---|
| D1 | quantity 上限 | 1～99 | `@Max(100)` | order-spec.md §2.1、OrderDtos.java:27 | 以規格為準 | TC-{{FEATURE}}-002 |

「裁決」欄依使用者在確認點的回覆填入（未回覆者填「以規格為準（預設）」）。

## 疑似缺陷

（執行後由 QA 或 integration-test-gen 填寫；一個缺陷一個 ID，同一缺陷影響多個案例時全部列出）

| ID | 案例 | 預期 | 實際 | 可能原因 / 建議修正位置 |
|---|---|---|---|---|

## 可疑的現有行為

（僅 code 模式：預期結果依現有行為撰寫，但行為看起來可能不符業務需求，請確認）

| ID | 案例 | 現有行為 | 疑慮 | 位置 |
|---|---|---|---|---|
| S1 | TC-{{FEATURE}}-020 | 重複送出相同請求會建立兩筆訂單 | 是否應有冪等鍵 | OrderService.java:30 |

## 風險與待確認事項

| ID | 類別 | 說明 | 建議 |
|---|---|---|---|
| G1 | 規格缺口 | 規格要求所有錯誤回 `{code,message}`，但 401/403 由框架產生空 body | 請確認規格意圖 |
| R1 | 風險 | remark 可存中文，資料庫若為 BYTE 語意，100 個中文字會超過長度 | 與 DBA 確認 NLS_LENGTH_SEMANTICS |

## 變更紀錄

| 日期 | 模式 | 來源版本 | 變更摘要 |
|---|---|---|---|
| YYYY-MM-DD | both | spec v1.2 | 初版：新增 N |
