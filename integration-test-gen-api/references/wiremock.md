# WireMock：stub 第三方 HTTP API

使用 `org.wiremock:wiremock-standalone`（已 shade Jetty，與 Boot 4 的 Tomcat 不衝突），以 **JVM singleton 的 `WireMockServer`** 啟動。不使用第三方的 Spring Boot 整合套件。

## 接線（為什麼是 singleton）

**不要**用 `@RegisterExtension WireMockExtension`：JUnit 會在每個 `@Nested` 類別與每個測試類別的 beforeAll/afterAll 重啟它並換一個新的動態 port，但 Spring context 被快取、仍指向第一次的 port → 之後所有外部呼叫 connection refused，程式把它轉成 503，看起來像產品缺陷。（實測發生過。）

正確寫法（已在 base class 模板中）：

```java
protected static final WireMockServer INVENTORY =
        new WireMockServer(wireMockConfig().dynamicPort().http2PlainDisabled(true));

static {
    ORACLE.start();
    INVENTORY.start();
}

@DynamicPropertySource
static void externalServices(DynamicPropertyRegistry registry) {
    registry.add("inventory.base-url", INVENTORY::baseUrl);
}

@BeforeEach
void resetEnvironment() {
    ...
    INVENTORY.resetAll();   // 每個測試前清除 stub 與請求紀錄
}
```

- **一律加上 `.http2PlainDisabled(true)`**：Boot 4 的 `RestClient` 預設用 JDK HttpClient，它對帶 body 的 POST/PUT 嘗試 h2c 升級，WireMock 會回 `RST_STREAM`，client 得到 `IOException: Received RST_STREAM: Stream cancelled`（實測；GET 不受影響，所以只測 GET 的專案不會發現）。
- **每個外部服務一個 `WireMockServer`**，以服務命名（`INVENTORY`、`PAYMENT`），各自對應自己的 base-url property，並在 `@BeforeEach` 各自 `resetAll()`。
- property 名稱從程式碼找：`@Value("${...}")`、`@ConfigurationProperties`、`RestClient.Builder.baseUrl(...)`、`@HttpExchange` 的 client 設定。
- base-url 若包含路徑前綴（例如 `https://x/inventory/v1`），用 `() -> INVENTORY.baseUrl() + "/inventory/v1"`。
- 沒有外部服務 → 刪除 base class 中 `External HTTP services` 區段、`resetAll()` 那一行，以及 pom 的 wiremock 依賴。

## 每個測試中設定 stub

```java
INVENTORY.stubFor(get(urlEqualTo("/api/inventory/ABC-0001"))
        .willReturn(okJson(TestData.read("order/wiremock/inventory-abc-0001-available-10.json"))));
```

- 回應 body 放在 `testdata/<feature>/wiremock/<service>-<情境>.json`，透過 `TestData.read()` 讀取（不用 WireMock 的 `__files` 目錄機制）。
- **WireMock 方法要逐一 static import**（`get`、`urlEqualTo`、`okJson`、`aResponse`、`getRequestedFor`、`anyRequestedFor`、`anyUrl`…）。`import static ...WireMock.*` 會和 Hamcrest 的 `equalTo`、`containsString` 衝突，導致 RestAssured 的 `.body(...)` 編譯失敗。

## 外部依賴案例

| 情境 | stub | 何時設計 |
|---|---|---|
| 正常回應 | `okJson(...)` | 一律 |
| 對方 404 | `aResponse().withStatus(404)` | 程式或規格有定義此分支時 |
| 對方 5xx | `aResponse().withStatus(500)` | 程式或規格有定義此分支時 |
| 連線失敗 | `aResponse().withFault(Fault.CONNECTION_RESET_BY_PEER)` | 程式有捕捉 I/O 例外或規格有定義時 |
| 逾時 | `aResponse().withFixedDelay(ms)`，ms 大於 client 的 read timeout | client 有設定 timeout 時；沒有 → 列入風險「外部呼叫無 timeout」 |
| 格式錯誤 / 缺欄位 | `okJson("not-json")` | **只在規格或程式有定義此行為時**；否則列入風險「未處理外部回應格式錯誤」，不設計案例 |

原則：不為「程式和規格都沒定義」的分支設計案例（它的預期值不存在），改列入「風險與待確認事項」。

## 驗證呼叫

需要確認「有呼叫 / 沒呼叫 / 帶了什麼參數」時：

```java
INVENTORY.verify(1, getRequestedFor(urlEqualTo("/api/inventory/ABC-0001")));
INVENTORY.verify(0, anyRequestedFor(anyUrl()));   // 例如驗證失敗時不應呼叫外部服務
```

## 除錯：哪些失敗是環境問題

| 症狀 | 原因 | 分類 |
|---|---|---|
| WireMock log 出現 `Request was not matched`，API 依程式邏輯回 4xx/5xx | stub 的 URL/method/header 不符 | 環境錯誤，修 stub |
| **多個不同案例同時出現外部服務 503 / connection refused**，而單獨跑某個 `@Nested` 類別會通過 | WireMock 生命週期或 port 問題（例如誤用 `WireMockExtension`） | 環境錯誤，修 base class |
| 只有設計成 5xx 的案例回 503 | 正常 | — |
| POST/PUT 外部呼叫得到 `RST_STREAM` / `Stream cancelled`，GET 正常 | WireMock 未設 `http2PlainDisabled(true)` | 環境錯誤，修 base class |
