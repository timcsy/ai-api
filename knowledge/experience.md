# 經驗

> 跨 8 弧去重合併的蒸餾教訓——不是 changelog，而是會影響未來決策的**判準**。保持一頁可讀；
> 每條的完整因果軌跡放 `history/`、完整現場放 `episodes/`、早期工具坑放 `history/lessons-archive.md`。

## 教訓

### 採用外部工具前先確認「形態」並實測能力邊界；build-vs-adopt 以「領域第一公民是否同軸」判
- **理論說**：vision 寫「以 X 為核心」＝會享受 X 的完整形態；抽象層八成會 normalize 掉進階欄位。
- **實際發生**：001 research 決定用 LiteLLM **Proxy Server**、實作卻漂移成 library-only，多花工又揹依賴沒享
  好處（Phase 3b 才被使用者點破）。反之 Responses：plan 階段 `inspect.signature(litellm.aresponses)` 證實它
  已涵蓋完整介面，推翻「要自寫 raw pass-through」的臆測。realtime：litellm Proxy form 讓音訊繞過 gateway、
  失去歸戶與撤回 → 選 build 薄 relay。
- **教訓**：工具的**形態**（lib/service/framework）與**我們採哪個形態**要在 specify 前明確定；決策前用 5 分鐘
  `inspect.signature`/`print(回傳)` 驗能力邊界，別憑臆測論證自寫。功能重疊 ≠ 該 adopt——判準是「領域第一公民同
  不同軸」（litellm 是 key/user/team，我們是「分配 = member×model」）；對已兌現價值的核心，門檻再升一級。
- **來源**：`episodes/2026-06-12-realtime該build還是adopt.md`、`history/001-litellm形態從ProxyServer到library-only.md`、`concepts/功能重疊不等於該adopt判準是領域第一公民同不同軸.md`；Arc 1/4/5/6。

### 安全相關設定一律「啟動時 fail-fast」，誤觸範圍才是 0
- **理論說**：設定缺失或不安全，等到第一次用到才壞就好（惰性檢查）。
- **實際發生**：Fernet key 惰性化 → pod healthy、admin 第一次建 credential 才炸隱晦 500；allowlist 空、bootstrap
  token 為公開預設值都是同類定時炸彈。
- **教訓**：安全預設（金鑰、後門 token、allowlist、redirect 白名單）啟動時驗證並 fail-fast / fail-closed；
  「啟動就拒絕」比「用到才壞」CP 值高一個量級。沿用既有環境訊號（`COOKIE_SECURE`）判 production 比新增 `APP_ENV` 省心。
- **來源**：`services/crypto.py`、`main.py create_app()`；Arc 1/2。

### 「部署完成」的驗收要含「指定的人真能登入操作」，不只 pod healthy
- **實際發生**：使用者問「部署上去後管理員會是誰？」才發現全新 DB 無 admin、後台只吃 session、OIDC 註冊者一律
  非 admin → 部署完成卻沒人進得了後台。
- **教訓**：session-only 後台 + 不自動 seed 管理員的系統，首位 admin 佈建是部署一等公民（idempotent CLI +
  helm hook，排在 migrate 之後）。bootstrap token 退為 break-glass。
- **來源**：`episodes/2026-05-27-部署上去後管理員會是誰.md`、`history/004-bootstrap-admin-token從主要保護降為break-glass.md`；Arc 1。

### 串流端點的副作用要綁在「資料已到且連線仍在」的事件點，別放 `finally`
- **理論說**：計費/稽核放在 generator 的 `finally`，正常或斷線都會記到。
- **實際發生**：Codex/SDK 收到最後一個 event 後**立刻斷線** → Starlette 取消任務 → `finally` 在 `CancelledError`
  （Python 3.11 繼承 **`BaseException`**、`except Exception` 接不到）情境執行 → `await commit()` 被打斷 → 用量默默
  消失、連 log 都沒有。curl 讀到串流尾才關，所以「測得到、Codex 記不到」極難察覺。responses（Arc 4）與 chat
  completions（Arc 8）踩同款坑。
- **教訓**：收到 usage/`response.completed` 當下就用 **fresh session** 立即記帳（請求 session 在 StreamingResponse
  body 執行時已關）；`finally` 只留 best-effort 且 `except BaseException` 並 log。別假設上游 usage chunk 形狀
  （Azure/litellm 把 usage 掛在非空 choices chunk 上）；gateway 要能自己 include_usage 計費、又幫沒要的 client 過濾。
- **來源**：`proxy/responses.py`、`proxy/chat.py` `_record_fresh`；`concepts/串流的事後記帳要綁在收到usage那一刻.md`；Arc 4/8。

### 「後端有 API/欄位」≠「使用者用得到」——這是隱性債，會被使用者「靠工程師」掩蓋
- **實際發生**：unquarantine 端點早在、分配列卻無按鈕；access rules CRUD 全有卻無頁面；逐筆端點在、admin 前端沒接；
  `cost_usd` DB 有記卻沒序列化出去。使用者實際取得能力的成本是「找工程師/下 SQL」。
- **教訓**：每個 backend endpoint 在 PR 要回答「使用者怎麼觸發這件事」；答案是「靠 curl/SQL」就是 UI 缺位、
  列為**未完成**（原則 6）。可觀測性分「彙總層 vs 逐筆層」兩條線各自查；**DB 有記的欄位要確認有序列化出去**。
- **來源**：`frontend/src/routes/admin/*`、`api/records.py`；Arc 3/4/6/8。

### 新增/放寬一個欄位要追到「所有讀寫與顯示點」——grep 姊妹欄位/隱形耦合當 DoD
- **實際發生**：加 `cached_input_per_1k` 漏接 5 個前端頁 + 價目 API；config 從 env 搬 DB 漏改 `apply_rebalance`
  讀取點留平行真理；放寬 email → 帳號時，schema 驗證/字串切分/規則比對/UI 標籤全是把它當 email 的隱形耦合。
- **教訓**：欄位成本不在 schema，在「它要在多少地方被讀出來」。新增/放寬後立即 `grep` 既有姊妹欄位或所有把它
  當某型別用的地方，逐一決定要不要帶上；config 搬單一入口時**所有 sink 一次全改**，漏一個就是「顯示≠執法」的沉默 drift。
- **來源**：`services/pricing.py`、`auth/identifier.py`；Arc 4/7/8。

### dev SQLite / prod Postgres 的結構性差異會遮 bug——回歸守門要斷言結構、不能只跑值
- **實際發生**：tz-naive datetime、循環 FK（`create_all` topo sort 排不出）、額度欄 INT4 溢位、FK cascade 語意，
  **本機/CI 全綠、只有 Postgres 才炸**（SQLite 寬鬆：64-bit INTEGER、FK 排序寬鬆、未開 FK pragma）。
- **教訓**：凡「會破 21 億」的計數/額度欄預設 `BigInteger` 且**斷言欄位型別**；連帶刪除**服務層 ORM 顯式做**
  別靠 DB ondelete（可攜、可測、可插稽核）；循環 FK 加 `use_alter`；本機自檢用 `metadata.sorted_tables` 逼硬錯。
  改結構/列舉對映後**全套件重跑**（testcontainers Postgres 本機不重跑會漏）。
- **來源**：`history/lessons-archive.md`（tz-aware/循環 FK）、Arc 6 D6、Arc 8 D-BigInteger；Arc 1/4/6/8。

### 「可見性」與「可編輯性」要分開判——判準 = 改錯爆炸半徑 × 改動頻率
- **實際發生**：admin 想調 body size，做成可編輯 UI 有 chicken-and-egg（被擋的人去動擋自己的東西）+ reload 成本 +
  誤觸不對稱；但「完全不出現」又讓人撞到才知道上限。反之配額池 T/異常門檻本質是業務治理決策，該可編。
- **教訓**：infra 類（body size/timeout/replica/DB pool/cookie）改錯半徑大且低頻 → **UI 唯讀顯示、真理留 Helm**；
  業務治理類（access rules/tag/價目/**配額**/redirect 白名單）→ 搬 DB 單例讓 admin 自助編輯。用同一 Helm value
  同時注 nginx + backend env 確保「顯示值 = 執法值」。
- **來源**：`api/admin_system.py`、`concepts/env設定搬DB單例用lazy-seed保首次零行為變更.md`；Arc 4/7。

### 同一概念做兩份必 drift → 第一次就抽單一共用元件 / 單一真理
- **實際發生**：分配詳情與型錄詳情各做一套「如何呼叫」→ 標題/佔位符/去前綴 slug 全不一樣、一份還跑不動；
  混合 raw+litellm 雙路徑；「能不能測」與「怎麼測」兩處平行維護 → 靜默假成功「通過 0ms」。
- **教訓**：同一概念在兩處呈現/兩處判斷，第一次就抽共用元件（`ApiUsageExample`）或讓能力查詢**從執行定義衍生**
  （`is_testable(k) := k in RECIPES`）；複製出的兩份必 drift 並累積隱性 bug。呼應原則 5。
- **來源**：`episodes/2026-05-26-auto-tag揭露全站錯誤封包bug.md`、`components/api-usage-example.tsx`、`services/model_test.py`；Arc 3/5/6.

### 新增對外連線/新上游行為要真機/真 cluster/真上游才暴露——CI mock 全測不出來
- **實際發生**：SMTP 587 撞 NetworkPolicy egress（只放 443/5432/53）；`/v1/ocr` litellm 只認 `azure_ai/` 不認
  `azure/`（「壞 token→401」在進 litellm 前就被擋、遮住路由 bug）；nginx generic `/v1` 沒設 timeout → 60 秒 504；
  multipart `UploadFile` fastapi vs starlette `isinstance` False（mock 照單全收遮住型別契約）；混中文 shell `$VAR`
  接全形括號在 C locale 炸。
- **教訓**：任何新增對外連線（新 port/host/webhook）先問「egress 開了嗎」；端點驗收要「帶真憑證對真模型成功跑
  一次」（401 只證閘門在、不證閘門後路通）；**回的錯誤長什麼樣就能定位是哪一層**（nginx HTML ≠ 閘道 JSON，
  `server:` 標頭揭穿拓撲，別假設）；「我方塑形後交上游」的轉換要直接斷言塑形結果、不能只看 mock 回 200；
  本機測不出的類別（型別/溢位/locale/timeout）用**規則掃描當守門**。改前端 nginx = 重建前端 image。
- **來源**：`episodes/2026-05-22-SSO-live驗證卡三輪.md`、`episodes/2026-06-08-Codex三平台真機三坑.md`、`proxy/upstream.py`、`deploy/docker/*`、chart egress；Arc 4/5/6/8。

### 別 overload 既有欄位——新增狀態先問「這是哪條軸」
- **實際發生**：把 `responses`（gateway 端點可用性，軸③）從 litellm `mode` 推導、塞進「模型能力」（軸②，外部同步
  管轄）→ 同步一動就把 admin 設的 responses 洗掉、Codex 突然不能用（latent bug）。realtime 同理是能力軸非 mode。
- **教訓**：新增狀態先分辨軸（①原生 API 型態 ②模型能力 ③我們的端點可用性 ④客戶端工具）；把「我們的、可實測可
  覆寫」塞進「外部同步管轄」＝把易變核心綁到快變邊緣。三軸解耦，會變的能力做 runtime 實測 + admin 可覆寫。
- **來源**：`services/responses_support.py`、`concepts/模型資訊的三軸要正交不可overload一個欄位.md`；Arc 5/6。

### 相對/比例門檻需足量樣本才可信；證據不足退絕對門檻，別靠調鬆倍數
- **實際發生**：baseline 稀疏（某分配 3.65 次/hr）時比例規則荒謬——研習示範 103 次就觸發隔離、正常人吃 403。
- **教訓**：`baseline_total < baseline_min_calls` 時不套比例、改絕對量門檻（但真離譜仍照抓）；「平時判斷別那麼嚴」
  的正解是補統計脆弱點，不是無腦調鬆（會放過真濫用）。保護型自動化要給 admin 一個暫停旋鈕（含到期自動恢復），
  因硬天花板（配額）本就存在、暫停風險有界。
- **來源**：`episodes/2026-07-02-研習誤隔離逼出異常偵測v2.md`、`episodes/2026-06-03-admin下班時段收到自動隔離email.md`、`history/012-異常偵測從v1比例門檻到v2稀疏baseline退絕對.md`；Arc 7/8。

### gateway 轉發任意 client 參數給任意模型 → 反應式重試（drop / inject），別維護每模型參數表
- **實際發生**：補 chat 參數 passthrough 後，推理模型只吃 `temperature=1`（多餘要 drop）、diarization 缺
  `chunking_strategy`（缺的要 inject）——同一枚硬幣兩面。litellm `drop_params` 依賴內建模型表，對自訂 Azure
  deployment 名（任意別名）**無效**。
- **教訓**：真正 provider-agnostic 的作法是 catch 上游 400 → 從錯誤訊息 regex 出 param → drop/inject 該參數 →
  重試（每次一個、有界終止）；降級要保證不重複計費（只在成功後記帳、失敗路徑無 token 不寫 record）。**同一招有
  第三條路徑：改寫「內容」**——client 送的對話本身撞 provider 硬限時,catch 特定 4xx → 改寫 `input`/`messages`
  → 重試一次,**只在撞到才動**（保真）：圖超限丟最舊的圖、`invalid_encrypted_content` 丟 reasoning 並剝加密。
  並要**分辨誰的錯**：`404 DeploymentNotFound`/401/403 是我方/基建,不可透傳成 client 4xx,維持 502。
- **來源**：`proxy/chat.py`、`proxy/image_trim.py`、`concepts/gateway轉發任意參數就要有drop和inject兩條降級路徑.md`；Arc 8/9。

### 多把同 provider 憑證可能是「不同資源」；靠模型釘定路由,別盲目輪詢
- **實際發生**：ccsh 加第二把 azure（不同 endpoint、deployment 不重疊）後,round-robin 把模型派到沒有該 deployment
  的資源 → 間歇 `404 DeploymentNotFound`（「重試就好」）。推翻「多把 key＝負載分散」的舊假設。
- **教訓**：把「同 provider 多把憑證」當**可能是不同資源**,用 `model_catalog.provider_credential_id` 把模型釘到
  擁有它的那把（未釘才 round-robin；正式與**後台測試端點都要**尊重 pin）。「哪資源有哪 deployment」**實查 Azure
  `/deployments`、別臆測**。副作用要吞：跨資源切模型時 Responses 的加密 reasoning 解不開（反應式剝除緩解）。
- **來源**：`concepts/同一provider的多把憑證可能是不同資源要靠模型釘定路由.md`、`history/011-*`；Arc 9。

### LLM gateway 的容器資源要按「最大 payload 解析尖峰」抓;單核 node 的 rollout 要 maxSurge=0
- **實際發生**：長上下文/多模態 Responses payload（實見 ~34 萬 prompt tokens、數 MB JSON）解析時記憶體爆衝,
  512Mi limit 在併發大請求下把**每顆** pod OOMKilled → crash-loop → 全體 502（前端另一組 pod 還活著,首頁 200
  易誤判為正常）。另:單核 node 的 CPU requests 近滿,預設 rollout 的 maxSurge 要多起一顆排不上 → rollout 卡住
  （舊 pod 續跑不中斷,但新版上不去）。
- **教訓**：gateway 的記憶體 limit 按**最壞 payload 的解析尖峰**抓、別按閒置量（512Mi→2Gi）;`exit 137` 先查
  OOMKilled 而非「算力不足」。資源吃緊的單核 node,Deployment 設 **maxSurge=0/maxUnavailable=1** 就地替換,
  否則每次部署都卡。把這些預設寫進 helm values,別只靠 `--set`（不帶 `--reuse-values` 會打回預設）。
- **來源**：`episodes/2026-06-29-ccsh高併發塞車事故.md`、`deploy/helm/ai-api/values.yaml`、`templates/deployment.yaml`；Arc 9。

### 給非技術使用者的安裝腳本:產生的設定檔守 ASCII;未驗證改動先在一台真機驗再上
- **實際發生**:在安裝腳本寫的 `config.toml` 加一行 `openai_base_url`(讓舊對話導回本平台),註解裡放了**非 ASCII
  破折號「—」**;PowerShell `Set-Content` 預設非 UTF-8,在中文 Windows 把它寫成壞位元組 → 檔案不是合法 UTF-8 →
  **Codex 整個打不開**(非技術使用者直接被鎖死、無自救能力)。而我是**沒在真機驗證就把它上到主要安裝路徑**。
- **教訓**:① **凡是程式產生、要給別的程式載入的設定檔,內容守 ASCII**(或確保 UTF-8 無 BOM);一個藏在註解裡的
  非 ASCII 字元就能讓整個檔案報廢——別假設寫檔 API 是 UTF-8(`Set-Content` 不是)。② **會落到非技術使用者「主要
  安裝路徑」的未驗證改動,先在一台真機確認「不只跑得過、而且 app 打得開」再上**;壞掉時他們沒有自救能力,代價比
  一般回歸高一個量級——這跟「安全設定啟動時 fail-fast」同精神:誤觸範圍要壓到最小。設定鍵本身是對的(`openai_base_url`
  是官方頂層鍵),坑在**編碼**與**流程**,不在功能。
- **來源**:`install/codex.ps1.tmpl`/`codex.sh.tmpl`(ASCII 維護註記 + 測試斷言)、`draft/2026-12-18-arc9…`;Arc 9。

### 新版接流量的條件是「它需要的東西都到位了」，不是「程序活著」
- **理論說**：部署前會先跑資料庫變更，健康檢查通過就能接流量。
- **實際發生**：叢集保存的設定把資料庫變更關掉了，筆記有寫但漏看；新版讀不到新欄位，健康檢查照樣是綠的，約 37 秒內
  25 次請求失敗。同一套升級指令還會悄悄略過 chart 新增的預設值（`--reuse-values`）。
- **教訓**：靠人記得的前提，要改成程式自己檢查。就緒檢查要問「資料庫版本夠新嗎」，不夠新就不接流量、讓舊版繼續服務；
  部署腳本固定帶必要的開關，並用 `--reset-then-reuse-values`。
- **來源**：commit 0f2de03（`/readyz`、`tests/integration/test_readiness.py`）；2026-12-29 rev 47；Arc 10。

### 等鎖的變更本身就是鎖：改結構要有等待上限，等外部回應前要先放掉資料庫
- **情境**：加三個可為空的欄位，本來是瞬間的事。部署時它在等一個還在等模型回答的請求，之後所有查成員資料的請求都排在它後面；約兩分半內使用者的請求都卡住，直到人工取消那次變更。
- **原因**：請求在等上游的幾十秒裡一直開著交易；只讀過的表也算佔著。「變更很快」只計算了執行時間，沒算等待時間。測試環境沒有同時進行的請求，所以每次都瞬間完成。
- **準則**：判斷一個結構變更安不安全，看的是「它等待時誰會跟著等」，不是它要跑多久。等待上限要比使用者能忍受的時間短，等不到就退讓再試。任何要等外部服務的地方，等待前不可持有資料庫連線。
- 取消之後要再查一次有沒有殘留：自動重試的那一次又排了隊。
- 來源：`tests/integration/test_nothing_held_while_waiting.py`、`tests/integration/test_migrations_postgres.py`、`alembic/env.py`（2026-12-29）。

### 保護機制的好壞，看「觸發後有多少次被人撤銷」
- **理論說**：偵測到異常就停用，先保護大家，錯了再解除。
- **實際發生**：八月以後的每一次自動停用，管理員都解除了；被擋的是認真使用的人，最久等了四天多。先前只想調高門檻，
  查了觸發原因才發現全由另一條規則造成，調那個數字不會有任何改變。
- **教訓**：每次觸發都被撤銷的規則，不是太敏感，是反應錯了。先問「錯的時候代價是什麼」：能自動恢復的（放慢）可以早一點做，
  要人解鎖的（停用）只留給確定的情況。另外，拒絕的方式要看呼叫端怎麼反應：Codex 收到 429 不重試，回錯誤等於中斷工作。
- **來源**：`history/021-用太快從自動停用到提醒與放慢.md`、`services/pace.py`；2026-12-29。

### 偶發失敗的測試先當成真的問題查，重跑變綠只是把它藏起來
- **實際發生**：推送一個只改畫面的提交，CI 卻有一個沒碰過的測試失敗。原因是管理員通知在稽核紀錄存檔前就開始寄；資料庫慢一點，
  通知就找不到那筆紀錄而整封漏寄，線上也會這樣。
- **教訓**：在交易裡觸發的背景工作，要等交易存檔成功才開始；交易取消時也不該送出。測試要直接造出「還沒存檔」的時間差，不靠運氣。
- **來源**：`services/notifier_hook.py`、`tests/integration/test_notification_hooks.py`；2026-12-29。

### 會刪改使用者內容的補救，成功標準是「保留了多少」，不是「回了 200」
- **理論說**：上游拒絕就改寫請求再試一次，通過就算修好。
- **實際發生**：為了避開加密內容錯誤，把帶加密欄位的項目整項刪掉；請求都回 200，但線上結構統計顯示平均丟掉約九成項目，
  使用者只覺得模型「鬼打牆」。
- **教訓**：降級路徑要記錄並檢查刪了什麼、留了多少；能只刪欄位就不刪整項，必須刪時留下看得見的說明。
- **來源**：commit aaa33bf、`proxy/image_trim.py`、`draft/2026-12-18-arc9…`；Arc 9。

### 測試用的結構要來自真實來源；自己想像的，只會證明自己的想像
- **理論說**：測試全綠代表行為正確。
- **實際發生**：裁圖功能測試一直是綠的，線上卻從未生效，因為 Codex 的圖在工具結果裡，測試用的是另一種形狀。另外，測試
  用程式定義建表、正式環境用 migration 建表，兩邊有五處索引與唯一限制不同，沒有人發現。
- **教訓**：改寫別人送來的資料前，先取得線上的真實結構（去掉內容、只留形狀）當測試樣本；同一件事有兩份定義時，加一個
  比對兩者的測試，而不是各測各的。
- **來源**：commit aaa33bf、b133d6c（`tests/integration/test_schema_matches_models.py`）；Arc 9／10。

### 量測程式略過的情況，就是缺陷會躲的地方

- **情境**：30 頁量過 320px「沒有左右捲動」。後來看截圖，金鑰表格在卡片內被切掉，名稱要在表格裡捲動才看得到。
- **原因**：量測刻意略過「外層可捲動」的元素以免誤報，表格元件的外框剛好都可捲動，所以全部被略過。
- **準則**：量測要略過某類情況時，先問「真正的缺陷會不會長成這樣」；會，就改成列出來由人判斷。數字全過之後仍要看幾張截圖。
- 來源：`specs/062-simple-interface/`（2026-12-29）。

### 流程：feature 級（新表+migration+auth+安全）動工前先走 speckit；auth 上 production 前停下 review
- **實際發生**：OAuth 在「做完」目標下直接做、被維護者抓到沒走 spec；補救＝回填 spec/plan/tasks（那份 spec 同時
  當 auth review 文件），並在 review gate 停下等核准才合併。使用者說「亂」時先分辨是哪種亂（概念/找不到/缺結構/
  流程），別預設要大改資料模型——帳號管理的痛其實是「一次撈全部一個個點」，通用解 = 篩選 × 全選 × 批次。
- **教訓**：小改可直接動工，但 feature 級與安全相關一律先走 speckit + review gate；本機品質關卡逐字對齊 CI
  （範圍含 `tests/`、ruff **與** mypy、前端 vitest 全套 + tsc，別讓 pipe 吃掉退出碼，直推 main 時加倍重要）。
- **來源**：`episodes/2026-08-25-OAuth沒走speckit被抓.md`、`specs/057-*`、Arc 7/8 流程教訓。

## 關鍵延伸（主題觸發必讀）

| 觸發關鍵字 | MUST 讀 |
|---|---|
| litellm 形態 / build vs adopt / realtime | `history/001-litellm形態從ProxyServer到library-only.md` |
| 首位 admin / fail-fast / 部署驗收 | `history/004-bootstrap-admin-token從主要保護降為break-glass.md` |
| 串流計費 / CancelledError / usage chunk | `concepts/串流的事後記帳要綁在收到usage那一刻.md` |
| 部署順序 / migration / readiness / `--reuse-values` | experience「新版接流量的條件」；`/readyz` |
| migration 卡住 / 鎖 / idle in transaction / lock_timeout | experience「等鎖的變更本身就是鎖」；`alembic/env.py` |
| 早期工具坑（TS/Vitest/ESLint/tz/httpx） | `history/lessons-archive.md` |
| SQLite vs Postgres 差異 | `history/lessons-archive.md`、`history/006-*.md` |
| 三軸 / responses / overload | `concepts/模型資訊的三軸要正交不可overload一個欄位.md` |
| 反應式參數協商 / 圖超限 / 加密內容 / 降級重試 | `concepts/gateway轉發任意參數就要有drop和inject兩條降級路徑.md` |
| 多 provider 憑證 / 不同資源 / DeploymentNotFound / 模型釘定 / 切模型 | `concepts/同一provider的多把憑證可能是不同資源要靠模型釘定路由.md`、`history/011-*` |
| gateway 記憶體 / OOM / exit 137 / rollout 卡 / maxSurge | experience「容器資源按最大 payload 尖峰」；`deploy/helm/ai-api/`（單核 node） |
| 安裝腳本 / 產生 config / 非 ASCII / 編碼 / Set-Content / 舊對話 openai_base_url | experience「給非技術使用者的安裝腳本」；`install/codex.*.tmpl` |
| 治理設定 / env→DB / 單一真理 | `concepts/env設定搬DB單例用lazy-seed保首次零行為變更.md` |
