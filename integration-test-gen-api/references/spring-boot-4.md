# Spring Boot 4 整合測試寫法

已驗證組合（2026-11，以範例訂單服務跑過三種模式）：Spring Boot 4.1.3、Testcontainers 2.0.5（由 Boot BOM 管理）、RestAssured 6.3.0、WireMock 3.13.2、JUnit Jupiter 6、JDK 21+。

## Boot 4 與 3.x 的差異重點

- Starter 模組化：`spring-boot-starter-webmvc`、`spring-boot-starter-restclient`、`spring-boot-starter-security-oauth2-resource-server` 等。看 pom 判斷用了哪些功能。
- Jackson 3（`tools.jackson.*`）是預設。測試中**不要**自己 new `com.fasterxml.jackson.databind.ObjectMapper`；需要比對 JSON 時用 RestAssured 的 `body(...)` 斷言或 JSONAssert（`spring-boot-starter-test` 內含）。
- Testcontainers 2.x artifact 名稱有 `testcontainers-` 前綴：`testcontainers-junit-jupiter`、`testcontainers-oracle-free`。Oracle Free 的類別是 `org.testcontainers.oracle.OracleContainer`。
- `HttpStatus.UNPROCESSABLE_ENTITY` 已改名為 `UNPROCESSABLE_CONTENT`（422）。
- `@LocalServerPort` 在 `org.springframework.boot.test.web.server`。

## 測試骨架

```java
@SpringBootTest(webEnvironment = RANDOM_PORT)
@ActiveProfiles("it")
public abstract class AbstractIntegrationTest { ... }   // 見 assets/templates/AbstractIntegrationTest.java
```

- **所有 IT 類別繼承同一個 base class**，不要在子類別加任何會改變 Spring context 的註解（`@MockitoBean`、`@TestPropertySource`、不同的 `@ActiveProfiles`），否則會產生新的 context、拖慢速度。真的需要時在案例文件備註原因。
- Oracle 容器是 base class 的 `static final` 欄位，在 static 區塊啟動，`@ServiceConnection` 自動提供 DataSource 連線資訊，整個 JVM 只啟動一次。
- `@Transactional` 在 `RANDOM_PORT` 下**不會** rollback 伺服器端的寫入（請求在另一條執行緒）。清理一律用 `@Sql` 腳本。

## RestAssured 寫法

```java
given().header("Authorization", TestJwt.bearer("orders:write"))
       .contentType(ContentType.JSON)
       .body(TestData.read("order/json/tc001-request.json"))
.when().post("/api/orders")
.then().statusCode(201)
       .header("Location", matchesPattern("/api/orders/\\d+"))
       .body("status", equalTo("CREATED"))
       .body("totalAmount", decimal("240.00"));   // ItMatchers.decimal：不受 scale 與數字型別影響
```

- **金額與小數一律用 `ItMatchers.decimal("…")`**（模板 `support/ItMatchers.java`）。原因（實測）：RestAssured 把 JSON `120` 解析為 `Integer`、`120.5` 解析為 `Float`；而從 Oracle `NUMBER(10,2)` 讀回的值序列化時常會掉尾端 0（建立時回 `120.00`、查詢時回 `120`）。`equalTo(240.0f)`、`comparesEqualTo(new BigDecimal(...))` 都會因此誤判。
- 整體回應比對：`JSONAssert.assertEquals(TestData.read("order/json/tc001-response.json"), body, JSONCompareMode.LENIENT)`。
  - `JSONAssert.assertEquals` 會丟出受檢例外 `org.json.JSONException`，**測試方法要宣告 `throws Exception`**。
  - 預期檔只放穩定欄位：**不放 id、時間戳、金額/小數**（`240.00` 與 `240` 在 JSONAssert 中視為不同）。金額用 `decimal()` 個別斷言。
  - LENIENT 會忽略多出的欄位。
- 需要回傳的 id 時：`.extract().jsonPath().getLong("id")`。
- 多個案例使用相同 request（只有 stub 或 seed 不同）時，可共用前一個案例的 request 檔，並在案例明細的「前置條件與資料」中寫明引用哪個檔案。
- 重複的請求組裝或斷言可以抽成 IT 類別中的 private helper 方法。

## DB 狀態驗證

注入 `JdbcTemplate`，在 API 呼叫後直接查表驗證副作用（狀態、筆數、是否未寫入）。查詢條件用 API 回傳的 id 或業務鍵，不用猜測的 sequence 值。

```java
@Autowired JdbcTemplate jdbc;
assertThat(jdbc.queryForObject("SELECT STATUS FROM PURCHASE_ORDER WHERE ID = ?", String.class, id)).isEqualTo("CREATED");
```

負向案例要驗證「沒有寫入」：`SELECT COUNT(*) ...` 前後一致。

## 認證

### 偵測

- `spring-boot-starter-security-oauth2-resource-server` + 自訂 `JwtDecoder`（`NimbusJwtDecoder.withSecretKey`）→ HS256 共享金鑰：用 `TestJwt` 模板，在 `application-it.yml` 覆寫金鑰 property 為測試專用值。
- `NimbusJwtDecoder.withPublicKey` / `jwk-set-uri` / `issuer-uri` → 非對稱金鑰：`TestJwt` 改為測試期間產生 RSA 金鑰對，並在 `application-it.yml` 中提供公鑰（若 decoder 由 property 建立）或在 base class 以 `@DynamicPropertySource` 指到 WireMock 提供的 JWKS（`/.well-known/jwks.json`）。在階段一確認點說明採用哪一種。
- 授權規則來源：`authorizeHttpRequests` 的 matcher、`@PreAuthorize`。scope 會變成 `SCOPE_<scope>` authority；自訂 `JwtAuthenticationConverter` 時照它的 claim 名稱產生 token。
- 沒有 Spring Security → 不產生 `TestJwt`，不設計 401/403 案例。

### 必備的安全案例

- **認證（每個功能模組各一次即可**，挑任一受保護的 endpoint）：
  - 無 `Authorization` → 401
  - 簽章錯誤的 token → 401
  - 過期 token → 401
- **授權（每條不同的授權規則各一次）**：每個 endpoint 用「有效 token 但缺少它要求的 scope/role」→ 403。多個 endpoint 共用同一條規則（同一 matcher）時，可以只測一個並在備註說明。
- 有允許匿名的 endpoint 時，加一個「無 token 可存取」案例。

401/403 的回應 body 通常為空（由 Spring Security 產生，不經過 `@RestControllerAdvice`），只斷言狀態碼。若規格要求所有錯誤都有統一的錯誤 body，這屬於「規格缺口」（見 SKILL.md），列入風險，不要寫成會失敗的斷言，除非使用者裁決要測。

## Maven

- 依賴與外掛見 `assets/templates/pom-snippet.xml`。`spring-boot-starter-parent` 已為 failsafe 設好 `integration-test`/`verify` executions，只要在 `<build><plugins>` 宣告 `maven-failsafe-plugin` 即可。若專案不是用 starter-parent 而是 import BOM，需完整寫出 executions。
- 只跑單一 IT：`./mvnw -B verify -Dit.test=OrderIT -Dtest=NONE -Dsurefire.failIfNoSpecifiedTests=false`
- 只跑單一案例：`-Dit.test='OrderIT#tc012*'`
- 報告位置：`target/failsafe-reports/`
