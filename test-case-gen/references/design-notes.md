# 補充設計規則（取自 integration-test-gen 的技術 reference）

`test-design-api.md` / `test-design-batch.md` 與 integration-test-gen-* 共用、內容不可改，裡面提到的 `spring-boot-4.md`、`wiremock.md`、`spring-batch.md`、`oracle.md` 在本 skill 中**改看本檔同名章節**。本檔只保留「設計案例」需要的部分；寫測試程式碼的細節（stub 寫法、斷言 API）不需要。

整合測試 skill 裡的「斷言」在本 skill 改寫成 QA 可觀察的預期結果：回應內容、DB 查詢結果、檔案內容、外部系統是否收到呼叫（QA 查對方系統或 log）。

## spring-boot-4.md「必備的安全案例」

### 偵測（code / both 模式）

- `spring-boot-starter-security-oauth2-resource-server`、`SecurityFilterChain`、`JwtDecoder` → JWT 認證。
- 授權規則來源：`authorizeHttpRequests` 的 matcher、`@PreAuthorize`。scope 會變成 `SCOPE_<scope>` authority。
- 沒有 Spring Security（code 模式）或規格沒提到認證（spec 模式）→ 不設計 401/403 案例；spec 模式在「風險與待確認事項」記一筆「規格未定義認證方式」。

### 必備案例

- **認證（每個功能模組各一次即可**，挑任一受保護的 endpoint）：無 `Authorization` → 401；簽章錯誤的 token → 401；過期 token → 401。
- **授權（每條不同的授權規則各一次）**：有效 token 但缺少該 endpoint 要求的 scope/role → 403。多個 endpoint 共用同一條規則時只測一個並在備註說明。
- 有允許匿名的 endpoint 時，加一個「無 token 可存取」案例。
- 401/403 的回應 body 通常為空（由 Spring Security 產生），預期結果只寫狀態碼。規格要求所有錯誤都有統一錯誤 body 時，列為規格缺口。
- 前置條件寫「取得具 `orders:write` scope 的 token」這種描述；不寫取得 token 的指令（環境相依，由 QA 依「執行環境」欄位處理）。

## wiremock.md「外部依賴案例」

外部服務的情境在本 skill 寫成前置條件「外部服務 <名稱> 回應 <狀態/內容>」（QA 用測試環境的 mock 或對方測試資料達成）。

| 情境 | 何時設計 |
|---|---|
| 正常回應 | 一律 |
| 對方 404 | 程式或規格有定義此分支時 |
| 對方 5xx | 程式或規格有定義此分支時（Batch：一律設計一個 5xx 案例，Job `FAILED` 是框架行為） |
| 連線失敗 | 程式有捕捉 I/O 例外或規格有定義時 |
| 逾時 | client 有設定 timeout（code）或規格有定義時；否則列入風險「外部呼叫無 timeout」 |
| 格式錯誤 / 缺欄位 | 只在規格或程式有定義此行為時；否則列入風險 |

原則：不為「程式和規格都沒定義」的分支設計案例，改列入「風險與待確認事項」。

## oracle.md「BYTE/CHAR」

- 規格寫「最多 N 字（可含中文）」或程式 `@Size(max=N)` 對應可存中文的欄位：一定要設計「N 個中文字」的邊界案例（輸入值寫出實際字串，例如「測」× 100）。
- Oracle `VARCHAR2(n)` 預設是 BYTE 語意，AL32UTF8 下一個中文字 3 bytes；正式環境若是 BYTE，該案例會得到 500（ORA-12899）。在案例備註與「風險與待確認事項」寫明「依資料庫長度語意，可能 500」。
- 長度驗算用 `python3 -c "print(len('測'*100), len(('測'*100).encode()))"`，不要心算。

## spring-batch.md「偵測」與 Batch 注意事項

### 偵測（code / both 模式）

- Job：`@Bean Job` + `JobBuilder("<jobName>", ...)`；記下 job 名稱、Step 順序、流程（`next`、`on(...).to(...)`、decider）。
- 每個 Step：reader/processor/writer、chunk 大小、`faultTolerant()` 的 `skip(...)`、`skipLimit`、`retry`、`noSkip`、SkipListener（常負責寫錯誤檔）、`allowStartIfComplete`、`startLimit`。
- 參數：`JobParametersValidator`（必填/選填）、`incrementer`、`#{jobParameters['x']}`、排程或啟動程式實際怎麼組參數。
  - `DefaultJobParametersValidator` 只拒絕「缺少必填 key」，清單外的 key 只記 WARN。不要設計「多帶未定義參數應被拒絕」的案例，除非專案有自訂 validator。
  - `runAt` 這類每次都不同的 identifying 參數 → 同一營業日可以重跑，重跑語意（覆蓋/累加/拒絕）要從規格或程式判斷。
- 檔案：輸入/輸出目錄、檔名規則（日期格式）、編碼、分隔符號、標題列、header/footer。

### 預期結果寫法

- Job 結果：`COMPLETED` / `FAILED`；QA 從 `BATCH_JOB_EXECUTION.STATUS` 或 log 確認。
- 計數：各 Step 的 read / write / skip（從 `BATCH_STEP_EXECUTION` 的 `READ_COUNT`、`WRITE_COUNT`、`READ_SKIP_COUNT`、`PROCESS_SKIP_COUNT`、`WRITE_SKIP_COUNT` 確認）。
- 解析錯誤計入 read skip；processor 丟出的例外計入 process skip。
- `skipLimit(n)`：第 n+1 次 skip 使 Step `FAILED`。要測「剛好 n 筆」與「n+1 筆」。
- 錯誤檔的行順序可能與輸入檔不同（processor skip 會重新處理 chunk），預期結果寫「內容如下（順序不拘）」。
- Commit 次數（`BATCH_STEP_EXECUTION.COMMIT_COUNT`）：筆數 = chunk 大小 + 1 時可以寫 commitCount = 2；筆數**剛好等於** chunk 大小時不寫 commitCount（框架可能多一次空提交），只寫資料完整。規格寫「每 N 筆提交」時，另用「chunk 中途失敗後，前面已提交的資料仍保留」驗證。
- skip 上限觸發（第 n+1 筆）時的 skip 計數：不寫確切數字（失敗的那筆不一定計入），只寫 Step `FAILED`、後續 Step 未執行、已提交的資料。
- 失敗後 Step 是否執行：寫「settlementStep、notifyStep 未執行（BATCH_STEP_EXECUTION 無該 Step 紀錄）」。
- **一個案例只驗證自己的關注點**：錯誤檔格式只在錯誤代碼案例中驗證，其他案例不重複列。
- 排程：不測 cron 本身；cron 有規格要求時列為風險由人工確認。
