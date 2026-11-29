# {{FEATURE_TITLE}} 整合測試案例

<!-- 依模式取捨：code 模式「規格」寫「無」、刪除「差異清單」；spec 模式刪除「差異清單」；「可疑的現有行為」僅 code 模式。
     空章節寫「無」，不要刪標題以外的結構。 -->

| 項目 | 內容 |
|---|---|
| 功能 | {{feature}} |
| 測試目標 | `<jobName>`（<step1 → step2 → ...>），webEnvironment <NONE / RANDOM_PORT> |
| 模式 | spec / code / both（code 模式加註：預期結果依現有程式行為，通過不代表正確） |
| 來源 | 規格：`docs/spec/xxx.md`（版本/修改日期）或「無」；程式：`com.example.xxx` |
| 共用前置資料 | `seed.sql`：<摘要，例如 商品 ABC-0001 單價 100.00；客戶 900001 的 SHIPPED 訂單 2 筆> |
| 測試類別 | `src/test/java/.../{{Feature}}IT.java` |
| 測試資料 | `src/test/resources/testdata/{{feature}}/` |
| 狀態 | 草稿 / 已確認 / 已執行 |
| 最後更新 | YYYY-MM-DD |

## 案例總覽

| 案例 ID | 標題 | 優先級 | 類型 | 執行結果 |
|---|---|---|---|---|
| TC-{{FEATURE}}-001 | 全部有效資料應完成並產出結算檔 | P0 | 正向 | ✅ |
| TC-{{FEATURE}}-005 | 錯誤資料 6 筆超過略過上限應失敗 | P0 | 邊界 | ❌ BUG-{{FEATURE}}-1 |

執行結果圖例：✅ 通過、❌ 疑似缺陷、⏸ 停用（缺 DDL 等）、⚠️ 未解決的測試問題、⛔ 已廢棄、— 未產生（優先級篩選）、空白 尚未執行

## 案例明細

### TC-{{FEATURE}}-001 全部有效資料應完成並產出結算檔

- **優先級**：P0
- **類型**：正向
- **來源依據**：daily-settlement-spec.md §2、§3；DailySettlementJobConfig.java:60
- **測試方法**：`tc001_dailySettlementJob_withAllValidRecords_completes`
- **前置條件與資料**：
  - DB：`seed.sql`（客戶 900001 有 2 筆 SHIPPED 訂單）
  - 輸入檔：`files/tc001-input.csv`（2 筆有效）→ `price-20261121.csv`
  - 外部服務：會計系統回 200
- **步驟**：
  1. 以 `businessDate=2026-11-21` 啟動 `dailySettlementJob`
- **預期結果**：
  - Job `COMPLETED`；importPriceStep read=2、write=2、skip=0
  - DB：PRODUCT_PRICE 更新為新單價；DAILY_SETTLEMENT 新增 1 筆
  - 輸出檔：`settlement-20261121.csv` 與 `files/tc001-expected-settlement.csv` 逐行相同
  - 會計系統收到 `{"businessDate":"2026-11-21","customerCount":1,"totalAmount":339.50}`
- **預期值計算**：totalAmount = 2 × 120.00 + 1 × 99.50 = 339.50（有計算的案例才寫）
- **執行結果**：✅ 通過
- **備註**：

### TC-{{FEATURE}}-005 錯誤資料 6 筆超過略過上限應失敗

- **優先級**：P0
- **類型**：邊界
- **來源依據**：daily-settlement-spec.md §2.3
- **測試方法**：`tc005_dailySettlementJob_withSixInvalidLines_fails`
- **前置條件與資料**：
  - DB：`seed.sql`
  - 輸入檔：`files/tc005-input.csv`（1 筆有效、6 筆無效）→ `price-20261121.csv`
- **步驟**：
  1. 以 `businessDate=2026-11-21` 啟動 `dailySettlementJob`
- **預期結果**：
  - Job `FAILED`；importPriceStep `FAILED`，settlementStep、notifyStep 未執行
  - 會計系統未被呼叫
- **執行結果**：
- **備註**：

## 差異清單

（僅 both 模式）

| ID | 項目 | 規格 | 程式 | 位置 | 裁決 | 影響案例 |
|---|---|---|---|---|---|---|
| D1 | skip 上限 | 超過 5 筆失敗 | `skipLimit(10)` | daily-settlement-spec.md §2.3、DailySettlementJobConfig.java:53 | 以規格為準 | TC-{{FEATURE}}-005 |

「裁決」欄於階段二依使用者回覆填入（未回覆者填「以規格為準（預設）」）。

## 疑似缺陷

一個缺陷一個 ID；同一缺陷影響多個案例時全部列出。

| ID | 案例 | 預期 | 實際 | 可能原因 / 建議修正位置 |
|---|---|---|---|---|
| BUG-{{FEATURE}}-1 | TC-{{FEATURE}}-005 | Job FAILED，後續 Step 未執行 | Job COMPLETED | DailySettlementJobConfig.java:53 skip 上限應為 5 |

## 可疑的現有行為

（僅 code 模式：測試依現有行為通過，但行為看起來可能不符業務需求，請確認）

| ID | 案例 | 現有行為 | 疑慮 | 位置 |
|---|---|---|---|---|
| S1 | TC-{{FEATURE}}-020 | 同一營業日重跑會再次 INSERT，結算金額加倍 | 是否應覆蓋或拒絕 | DailySettlementJobConfig.java:187 |

## 風險與待確認事項

| ID | 類別 | 說明 | 建議 |
|---|---|---|---|
| G1 | 規格缺口 | 無法解析的日期應記為 PARSE_ERROR 還是 INVALID_EFFECTIVE_DATE | 請確認規格意圖 |
| R1 | 風險 | schema.sql 為推導產生，VARCHAR2 BYTE/CHAR 語意未確認 | 與正式環境 DDL 核對 |

## 變更紀錄

| 日期 | 模式 | 來源版本 | 變更摘要 |
|---|---|---|---|
| YYYY-MM-DD | both | spec v1.2 | 初版：新增 N |
