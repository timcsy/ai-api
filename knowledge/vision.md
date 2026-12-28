# 願景

## 問題陳述

組織內目前沒有統一的 AI API 存取方式。想用 AI 的人各自申請、各自付費、各自管理 API key，
無法盤點用量、無法管控成本、也無法把資源安全地分享給其他團隊或讓「不會寫程式的同事」用到 AI。

## 核心想法

自製 OpenAI 相容的組織內 AI API gateway，作為**單一分流入口**：

- **多 provider**：Azure OpenAI、OpenAI cloud、Anthropic、Gemini 等統一以 OpenAI 相容介面對成員開放；
  後續可加 self-hosted（Ollama / vLLM）。
- **Provider credential 由 admin 在 UI 管理**：API key 加密落 DB（Fernet），可新增/rotate/停用/稽核。
- **動態 catalog 可見性**：成員只看得到 admin 已加 key 且授權給自己的 model（credential gate ∩ access policy）。
- **存取規則以 Tag 為主**：admin 為 member 打 tag，每個 model 設允許/禁止 tag；改規則 = 改 tag。
- 開發者透過分配到的**應用金鑰**（一把可用一組 model）直接呼叫 API；每次依 request 的 model 歸戶到分配。
- **主流 agent 工具開箱即用**：以 OpenAI Responses API 對外，Codex 等把 base URL 指過來即可用；
  用量/成本統一歸戶。背後走多 provider 抽象（OpenAI/Azure 原生高保真、其他家自動橋接）。
- **多端點全開**：chat / responses / embedding / OCR / 圖片 / rerank / TTS / STT / moderation / search /
  image_edit / realtime——目錄能收 ⟺ gateway 服務得了（可達性）。
- 不會寫程式的成員透過外部「行政輔助服務」（以高額度豁免憑證呼叫本平台）間接享受 AI。
- 認證以彈性為本：Google Workspace SSO 最方便；本地登入可用帳號（非強制 email）；admin 可用成員清單、
  自動註冊規則、來源限制管控。**email 白名單僅在首位 admin 進來前作 bootstrap，之後不再生效。**
- 第一方網頁 app 可走 **OAuth（Authorization Code + PKCE）** 領長期金鑰（device flow 續留給 CLI）。
- 所有分配、用量、撤回在同一管理介面看得到；成員看得到自己的整體用量總覽 + 逐筆記錄。
- 平台提供**使用情境目錄**與**應用目錄**降低非技術者的進入門檻，並對突發狀況（自動隔離、upstream
  連續失敗、provider 憑證失效）主動 email 通知 admin（SMTP 由 admin 自助設定）。
- 成本/用量可按班級/群組/專案（tag）rollup。

## 現狀

平台已對組織開放使用，唯一部署在 ccsh 叢集（`ai.ccsh.tn.edu.tw`；tew 已於 2026-08-07 退役）。版號不記在這裡，以叢集為準。

階段 1–45 的程式都已上線。階段 45（年度預算下的自動額度）**預設不生效**：等維護者設定主力模型、填年度預算，看過一個月的
每日紀錄後再打開「正式啟用」。接下來沒有已承諾的新階段；候選見 `draft/`。

逐階段細節見 `history/completed-phases-detail.md`；因果轉移見 `history/NNN-*.md`；否決選項見 `history/tombstones.md`。

## 架構

- **底層**：自製 FastAPI gateway；上游經 `litellm`（**library only**，不啟用 Proxy server form——CVE
  集中度遠低、涵蓋 100+ provider 不必逐家寫 adapter）。所有 litellm 讀取集中在單一 adapter
  （`litellm_registry` / `proxy/upstream.py`）。**刻意例外**：`/v1/realtime` 直連供應商 WebSocket
  （直接依賴 `websockets`），不經 litellm——litellm 的 realtime 是 Proxy form / client 直連、音訊繞過
  gateway，會失去「歸戶到分配」與「即時撤回」（build-vs-adopt 以領域第一公民是否同軸判）。
- **端點層**：資料驅動 registry——`proxy/engine.py`（唯一執行流程）+ `endpoint_spec.py`（IOShape × Meter ×
  上游 call 三軸）+ `registry.py`（`EndpointSpec` 註冊表）；加同形態端點＝加一筆資料。串流端點（chat/
  responses）刻意不納入 registry（串流中記帳、形態不同）。
- **計費**：`PriceList`（append-only、point-in-time）是計費唯一真理；litellm `model_cost` 只當建議價/單位
  來源。`CallRecord`/`PriceList` 從 token 中心一般化為多單位（token/page/query/character/image/second），
  **NULL ⇒ token、token 路徑零回歸**；跨端點只以**花費（USD）**為共同分母。
- **Provider credential**：DB Fernet 加密 at rest，金鑰由 K8s Secret；建立時一次性顯示明文、事後只存指紋。
- **對外 API**：OpenAI 相容端點共用同一條前置 pipeline（憑證/分配/狀態/配額/model binding/存取政策/計費）；
  `/v1/responses` 統一經 `litellm.aresponses`（含 SSE streaming、tool calls、reasoning/cached 分項計費、
  `store`/`previous_response_id` 歸屬隔離 + TTL）；`GET /v1/models` 依金鑰 scope 回可呼叫模型。
  伺服器端記憶是 per-分配，續接不上時**明確吐錯不靜默降級**。反應式參數協商：轉發任意 client 參數給任意
  模型時，多餘的 drop、缺的 inject，靠上游 400 錯誤訊息重試（litellm `drop_params` 對自訂 Azure deployment
  名無效）。
- **認證**：Google Workspace SSO（OIDC 一律 email）+ 本地登入（可用帳號，未驗證識別碼）；成員清單為 access
  單一真理，白名單/自動註冊規則/來源限制為輔；異常偵測自動隔離可疑分配（service flag 豁免 by-design 爆量者，
  admin 可自助暫停）。第一方 OAuth（Auth Code + PKCE、無 client_secret、無 refresh、redirect 白名單 fail-closed）。
- **治理設定**：業務/治理設定（配額池 T/保底、異常門檻、OAuth redirect 白名單、通知）用 `CHECK id=1` DB 單例
  + env lazy-seed，admin 可自助編輯；infra 設定（body size/timeout）UI 唯讀顯示、真理留 Helm。
- **部署**：Kubernetes + Helm；Dockerfile 依賴層（from uv.lock）與專案碼層（`/app/src`）分離以穩定快取。
  相依以 Renovate 監看，異常可分鐘級回滾。
- **不在範圍**：行政輔助服務（獨立子專案，作平台的高額度使用者）；生產等級 K8s 叢集營運（組織 IT 負責）。

## 路線圖

> 已完成階段只列標題 + 完成標記 + 交付一句；細部成功標準/明確排除封存於
> [`history/completed-phases-detail.md`](history/completed-phases-detail.md)。日期為 git 完成日。

階段 1–44 已全部完成；每階段一句話的成果與日期已移到上述封存檔的〈路線圖原文〉。

### 階段 45：年度預算下的自動額度——主力模型放心用，進階模型按需要用
- [x] 程式完成（2026-12-29，ccsh 上線；spec 058、059、060）
- [ ] 正式啟用（維護者決定；啟用前只計算、不限制）— 讓更多學生放心使用：日常工作用便宜的主力模型，真的需要時自己就能用進階模型；預算快不夠時系統自動
  調節並提早提醒，管理員不必審核或解鎖。
- **模型分角色，不綁名稱**：主力（便宜、日常）／進階（較貴）。角色是後台可改的資料；新模型未分類前先算進階。
  換主力前用 `evals/model_roles/` 的題組比較品質與總花費。
- **三種狀態，自動切換**（任何狀態都不偷換模型；不能用時明確說明原因與可換的模型）：

  | 狀態 | 進階模型 | 主力模型 |
  |---|---|---|
  | 充裕 | 每人每月有額度，用完可自助加額 | 自由用 |
  | 偏緊 | 額度依剩餘預算自動縮小，先影響用量最高的人 | 自由用 |
  | 省用 | 暫停到下個月 | 自由用 |

- **數字都由管理員在後台填，不寫死也不必事先決定**：必填只有年度總額（可填台幣，匯率另填）與起訖日；其餘有預設值或依實際
  用量算出的建議值，可隨時改、改完下次計算生效、留稽核紀錄：
  - 預算：各月比重（寒暑假）、預備金比例。
  - 進階模型：每人每月額度、每次加額金額與次數上限、專案池金額。
  - 保護：個人安全上限、當日異常提醒的門檻。
  - 模型：每個模型的角色、哪一個是新安裝的預設。
  - 開關：只計算（影子模式）／正式啟用。
  - 未填年度總額時，只顯示花費，不預測也不限制。
  - 存檔前預覽影響：約合每月多少、依近期用量會有幾人碰到上限。
- 分三步交付，每一步都能單獨上線：
  1. **看得到、選得對**：模型角色與相對花費倍數；新安裝的 Codex 預設主力模型；個人頁顯示今天與本月花費、用在哪些模型；
     提醒寫明重要工作建議用進階模型，不說便宜的一樣好。
  2. **年度預算與提醒**：管理員填年度總額與起訖日，月額由剩餘金額與學期月份自動分配，未用完的攤到後面各月；預測約幾月
     用完；個人當日用量異常時提醒，並說明原因（對話太長／模型較貴／短時間暴衝）。三種狀態先只計算、不限制（影子模式）。
  3. **自動調節**：影子模式的數字確認合理後，啟用進階額度、自助加額與狀態切換；切換不需重新部署。
- 驗收標準：
  - 主力模型在預算可負擔時整個月可用；保留給它的金額依剩餘天數自動計算，不用固定比例。
  - 自助加額填用途即開通，沒有管理員核准；有次數與金額上限、從專案池扣、到期收回、事後可查。
  - 年度總額是硬上限，涵蓋所有端點（含 realtime）；未定價模型不會成為漏洞；服務型帳號可豁免。
  - 個人另有安全上限，防金鑰外洩或程式失控。
  - 管理員不處理任何通知時，系統仍能自行降級與恢復。
  - 每個人看得到自己的用量與占比，看不到他人的用量或排名。
- 推廣方式：分批開放，每批看一個月的實際使用率再開下一批；每學期依當時價格重算可開放人數。
- 之後再評估：老師的班級額度、教職員與學生分開計算總額、提早自動壓縮長對話、主力模型完成後由進階模型檢查。
- 前置（已決，2026-12-28）：額度單位改為成員（`history/017-額度單位從分配到成員.md`）；依歷史用量重播，不做馬太分配。
- 正式啟用期間，每模型 token 額度不再擋一般成員；個別設定的美元上限與服務型帳號照舊。
- 設計理由與未決項：[`draft/2026-12-24-個人總額度由成員自行分配的設計案.md`](draft/2026-12-24-個人總額度由成員自行分配的設計案.md)

## 關鍵延伸（主題觸發必讀）

| 觸發關鍵字 | MUST 讀 |
|---|---|
| 憑證模型 / M:N 演進 | `history/006-憑證分配從1比N到MxN-scoped-application-credential.md`、`concepts/憑證是應用金鑰其單位是分配而非token.md` |
| 已完成階段細節 | `history/completed-phases-detail.md` |
| 被否決的選項 | `history/tombstones.md` |
| 計費 / 多單位 / 配額 | `concepts/花費USD是跨計量單位的唯一共同分母.md` |
| 端點架構 | `concepts/加一個同形態端點應該等於加一筆資料.md` |
| UI 位置 / 端點架構 / 帳號識別 / 白名單 / 配額池的轉折 | `history/002-admin頁面分解從entity-CRUD到journey導向.md`、`history/003-價目UI位置從觀測hub到Model區.md`、`history/005-存取治理從email白名單到成員清單單一真理.md`、`history/009-端點從手寫handler到資料驅動registry.md`、`history/011-配額池T保底從Helm-value到DB單例.md`、`history/013-本地登入識別碼從EmailStr到自由帳號.md` |
| 治理設定 / env→DB | `concepts/env設定搬DB單例用lazy-seed保首次零行為變更.md` |
| 叢集 / rev 編號 | `history/014-叢集拓撲從tew雙叢集到ccsh唯一.md` |
