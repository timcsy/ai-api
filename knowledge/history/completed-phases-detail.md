# 已完成階段索引（階段 1–44）

> 本檔是階段索引（spec 編號 / migration / 交付重點 / 對應弧與轉移）。`vision.md`〈路線圖〉只留標題 +
> 完成標記 + 一句交付；因果轉移見 `history/NNN-*.md`；否決選項見 `tombstones.md`；早期工具坑見
> `lessons-archive.md`。**rev 數字提醒**：階段 1–39 敘述的 rev 是當時 tew 計數、2026-08-07 tew 退役後失效
> （見 `014-*`）；往後只認 ccsh 計數（截至 `9ec5eea` = ccsh rev 25）。

## 對照表

| 階段 | spec | migration | 交付重點 | 完成日 | 相關 history |
|---|---|---|---|---|---|
| 1 | 001 | 0001+ | 分流核心：gateway 代理 Azure、可撤回憑證、每次查 DB 現況 + server-side session | 2026-05-21 | 001 |
| 2 | 002 | | 認證抽象（Google OIDC + local password）、成員/分配 admin API | 2026-05-22 | 005 |
| 2.5 | 003 | | provider allowlist（空即 fail-fast）、NetworkPolicy、Trivy、per-alloc quota+異常、distroless | 2026-05-22 | |
| 2.6 | 005 | | workflow SHA pin、排程重掃開 issue、SBOM、lockfile fail-fast | 2026-05-22 | |
| 3a | 004 | PriceList/CallRecord | 多維用量、月配額、point-in-time 計費、CSV/JSON | 2026-05-22 | |
| 3b | 008/009/010 | 0011 | 前端 stack + member view + admin suite（5 視圖合併 PR、is_admin 雙軌） | 2026-05-24 | 002 |
| 3c | 006 | RebalanceLog | 自適應配額池（Σq=T、保底、quota_locked、service 豁免） | 2026-05-22 | |
| 4 | 007 | model_catalog | 模型為第一公民目錄 + facet filter；YAML upsert 永不刪 | 2026-05-23 | |
| 5 | 012 | provider_credentials/member_tags | 4 provider、Fernet 憑證、tag 存取、可見性=gate∩policy | 2026-05-25 | 001 |
| 5.1 | 013 | | admin sub-nav 11→6（journey-oriented） | 2026-05-25 | 002 |
| 5.2 | 014 | tag_rules/0012 | first-match-wins 自動 tag（regex 防 ReDoS） | 2026-05-26 | |
| 6 | 015 | self_service_reclaim_locks | 自助領取憑證 + 撤回鎖定 | 2026-05-26 | |
| 7 | 016 | (無) | 價目 admin UI（append-only）；落地即從觀測搬 Model 區 | 2026-05-27 | 003 |
| 8 | 017 | | create_admin CLI（helm hook）+ 啟動防呆；bootstrap token 退 break-glass | 2026-05-27 | 004 |
| 9 | 018 | (無) | `/me/usage`（本人隔離 + has_unpriced） | 2026-05-28 | |
| 10 | 020 | (無) | 成員端 polish；呼叫端點單一來源；admin 暫停/恢復憑證（019） | 2026-05-28 | |
| 11 | 021 | 0013 | `/v1/responses` 全鏈（統一 litellm、SSE、reasoning/cached 計費、store/TTL） | 2026-05-29 | |
| 12 | | | 白名單退 bootstrap-only；anomaly 對 service 豁免；quarantine 可視；公開化 MIT | 2026-05-30 | 005 |
| 13 | 022 | notification_config/0014 | admin 自助 SMTP + 去重寄信（首個 env→DB 單例） | 2026-06-03 | |
| 14 | 024 | (無) | 導入 recharts（單一色盤）；首頁最多 3 圖 | 2026-06-03 | |
| 15 | 023 | (無) | tag rollup（group_by=tag、刻意重疊、admin-only） | 2026-06-03 | |
| 16 | 025 | (無) | 手機 RWD（`.responsive-table`、Sheet；零新依賴） | 2026-06-03 | |
| 17 | 026 | (無) | 成員端用量圖表（範圍取自 session） | 2026-06-04 | |
| 18 | 028 | 0015 | 每分配多 per-device 憑證（Credential 1:N、裝置名 + last_used_at） | 2026-06-04 | 006 |
| 19 | 029 | device_authorizations/0016 | 一鍵裝 Codex + device-flow（RFC 8628 精神、三平台真機） | 2026-06-08 | |
| 20 | 030 | 0017 | scoped application credential（credential↔allocation M:N）；既有 token 零回歸 | 2026-06-05 | 006 |
| 21 | 031 | (無) | 統一「應用金鑰」、單一管理處、可改名；金鑰區降唯讀顯連坐 | 2026-06-05 | |
| 22 | 032 | (無) | 會員介面分頁化 + 金鑰/分配白話解釋 | 2026-06-05 | |
| 23 | 033 | 0018 | 目錄↔LiteLLM（建議來源 + 來源標記快照）；PriceList 仍是計費真理 | 2026-06-08 | |
| 24 | 034 | (無) | 模型編輯單一中樞、退役硬編價格範本 | 2026-06-08 | 002 |
| 25 | 035 | (無) | responses 三軸解耦、實測+手動雙來源、runtime 軟化閘門 | 2026-06-08 | 007 |
| 26 | 036 | (無) | 依 model_kind 測模型；會計費種類確認才打；只寫 audit | 2026-06-08 | 008 |
| 27 | 037 | (無) | 應用分頁（Codex 第一個應用） | 2026-06-09 | |
| 28 | | (無) | 應用商店化（tile + 詳情 + 推薦） | 2026-06-09 | |
| 29 | 038/040/041 | 0019 | 多端點開放 + 計費一般化（NULL⇒token 零回歸） | 2026-06-11 | |
| 30 | 039 | (無) | 成員安全刪除（ORM 顯式連帶、孤兒保留）+ 批次 | 2026-06-10 | |
| 31 | 042 | (無) | 資料驅動端點 registry（engine/spec/registry）+ moderation/search/image_edit | 2026-06-11 | 009 |
| 32 | 043 | (無) | `/v1/realtime` 直連 WS 薄 relay（不經 litellm）；按秒計費 | 2026-06-12 | |
| 33 | 046 | 0020 | 成本制配額（USD 月上限、不進池、取較嚴） | 2026-06-13 | |
| 34 | 049 | (無) | 「如何呼叫」可發現性（金鑰入口、應用總站、單一共用元件） | 2026-06-27 | |
| 35 | — | | 供應鏈 starlette/FastAPI major bump（**規劃中**，暫掛 2 CVE） | — | |
| 36 | 050 | (無) | `GET /v1/models`（依金鑰 scope）+ Copilot 卡真機 | 2026-06-28 | |
| 37 | 051 | (無) | 會員 IA 重排（純重排、單一 MAIN_NAV） | 2026-06-28 | |
| 38 | 052 | (無) | Codex 安裝硬化（codex logout + 整檔覆寫 + 備份 + 桌面版提醒） | 2026-06-29 | |
| 39 | 053 | pool_config/0021 | 配額池 T/保底移前端（DB 單例 + 建議值） | 2026-06-29 | 011 |
| 40 | 054 | anomaly_config/0022 | 異常偵測 v2（稀疏 baseline 退絕對 + admin 可暫停） | 2026-07-02 | 012 |
| 41 | 055 | (零) | 本地登入允許帳號（重用 email 欄） | 2026-07-02 | 013 |
| 42 | 056 | (零) | 逐筆記錄（cost_usd/quantity/unit + admin records + PerCallScatter） | 2026-07-03 | |
| 43 | 057 | 0024/0025 | 第一方 OAuth（Auth Code + PKCE）；redirect 白名單 admin 可編 | 2026-08-25 | 015 |
| 44 | (無 spec) | (無) | 帳號管理批次 + 篩選（成員 + 分配） | 2026-08-25 | |

## 階段 44 後的無 spec 維護（Arc 8，2026-08 為主）

上線後真機/真上游/真 cluster 暴露的一批修復（本機/CI 全綠）——各自的 why 已蒸餾進 `experience.md`：
OCR 圖片 passthrough（選填參數白名單）、chat/completions 串流（收到 usage 當下記帳）、推理模型 temperature
drop + diarization chunking_strategy inject（反應式參數協商）、multipart UploadFile（starlette vs fastapi
isinstance）、nginx generic `/v1` timeout（catch-all location）、BigInteger 溢位、shell `${VAR}` locale、
Dockerfile frozen-deps 慢拉治本（見 `016-*`）、last_used_at 短交易（見 `010-*`）、tew→ccsh 遷移（見 `014-*`）。

## 事故

- **2026-06-29 高併發塞車**（ccsh 遷入後）：last_used_at 熱列鎖跨慢呼叫 → 連線池打爆。治本見 `010-*`。
- **2026-08-06 GitHub Actions runner outage**：本機 buildx 直推 ghcr 逃生路（tag 沿用 `sha-<git短碼>`）。

## 路線圖原文（階段 1–44，2026-12-29 由 vision 移入）

### 階段 1：分流核心可運作
- [x] 完成（2026-05-21）— 自製 gateway 可代理 Azure OpenAI、可發行可撤回的憑證。

### 階段 2：身份驗證與成員管理
- [x] 完成（2026-05-22）— 彈性身份驗證（Google SSO + Local password）；admin API 可分配憑證。

### 階段 2.5：安全加固（Hardening）
- [x] 完成（2026-05-22）— provider allowlist、K8s NetworkPolicy、CI Trivy、per-allocation quota + 異常警報、distroless、per-IP 登入鎖。

### 階段 2.6：供應鏈 / Scanner 加固
- [x] 完成（2026-05-22）— workflow SHA pinning、排程重掃自動開 issue、SBOM、lockfile fail-fast。

### 階段 3a：用量觀測與費用計算（後端）
- [x] 完成（2026-05-22）— 多維度用量切分、月度配額、point-in-time 計費、CSV/JSON 匯出。

### 階段 3b：管理員 Web UI
- [x] 完成（2026-05-24）— React 19 + Vite + shadcn/ui；member view + admin suite（5 視圖合併 PR，`Member.is_admin` 雙軌認證）。（3b.7 Playwright E2E descope，見 tombstones）

### 階段 3c：自適應配額池（馬太效應 + 能量守恆）
- [x] 完成（2026-05-22）— 每月自動再分配 quota（Σq=T 守恆），含保底、`quota_locked`、服務型豁免、`RebalanceLog`。

### 階段 4：模型目錄 + 多面向 Filter
- [x] 完成（2026-05-23）— 以「模型」為第一公民的目錄；多 facet filter + faceted counts；載入 idempotent 不刪未列模型。

### 階段 5：多 Provider + Credential 管理 + Tag-based 存取規則
- [x] 完成（2026-05-25）— 4 家 provider；admin UI 管理 provider key + 存取規則；可見性 = credential gate ∩ access policy；tag 批次授權。

### 階段 5.1：管理員 UX 整併
- [x] 完成（2026-05-25）— sub-nav 11 → 6 條（journey-oriented），舊連結 redirect 相容。

### 階段 5.2：規則自動標籤
- [x] 完成（2026-05-26）— admin 定有序規則，新成員首次註冊 first-match-wins 自動貼 tag（regex 防 ReDoS）。

### 階段 6：自助領取憑證
- [x] 完成（2026-05-26）— admin 逐 model 開放，被允許者一鍵領取；撤回後鎖定需 admin 解鎖。

### 階段 7：價目表管理 UI
- [x] 完成（2026-05-27）— admin 檢視/新增 append-only 價目版本；目錄/分配顯示現價，缺價目標「未定價」。

### 階段 8：部署強化 / 首位管理員 bootstrap
- [x] 完成（2026-05-27）— `create_admin` CLI（helm hook Job）+ 預設/空 token 啟動防呆；bootstrap token 退為 break-glass。

### 階段 9：成員自助用量總覽
- [x] 完成（2026-05-28）— `GET /me/usage`（summary + 拆分 + `has_unpriced`，嚴格本人隔離）+ 儀表板用量摘要。

### 階段 10：使用體驗打磨（成員端為主）
- [x] 完成（2026-05-28）— 分配卡片顯示 display_name/現價/已用；三步上手引導；呼叫端點單一來源；admin 可暫停/恢復憑證。

### 階段 11：Responses API / Agent 工具（Codex）相容
- [x] 完成（2026-05-29）— `/v1/responses` 全鏈（統一 litellm 路由、SSE、工具呼叫、reasoning/cached 分項計費、store/previous_response_id 歸屬隔離 + TTL）；Codex 真機驗證。

### 階段 12：存取設計重組 + 維運可視性
- [x] 完成（2026-05-30）— 白名單退為 bootstrap-only；anomaly 對 service allocation 豁免；quarantine 徽章/解除；系統資訊唯讀卡；專案公開化（MIT）。

### 階段 13：管理員突發狀況通知（Email）
- [x] 完成（2026-06-03）— admin 自助 SMTP + 收件人 + 發測試信；3 種 audit event fire-and-forget 寄信，5 分鐘窗去重。

### 階段 14：Admin 視覺化強化
- [x] 完成（2026-06-03）— 導入首個 charting 依賴 recharts（單一色盤）；首頁最多 3 圖（隔離警示之上）+ 用量頁 donut/heatmap + 統一時段選擇器。

### 階段 15：Tag-based 群組成本 rollup
- [x] 完成（2026-06-03）— `aggregate_usage` 加 `group_by="tag"`（刻意重疊）+ 下鑽端點；admin-only。

### 階段 16：行動裝置（手機）體驗強化（RWD）
- [x] 完成（2026-06-03）— header 漢堡/Sheet、全站 grid/flex-wrap/truncate、`.responsive-table` 單一機制；零新依賴。

### 階段 17：成員自助用量視覺化（成員端圖表）
- [x] 完成（2026-06-04）— 成員 dashboard 每日趨勢 bar + 各 model donut；範圍 100% 取自 session。

### 階段 18：憑證模型重構（每分配多 per-device 憑證）
- [x] 完成（2026-06-04）— `Credential` 由 1:1 改「獨立 id + allocation FK + 裝置名 + last_used_at」（migration 0015，1:N per-device）。

### 階段 19：成員一鍵安裝 Codex + device-flow（零參數、不脫鉤）
- [x] 完成（2026-06-08，三平台真機驗收）— 一行指令 + 瀏覽器授權 mint per-device 憑證灌進 Codex；device_authorizations（migration 0016）。

### 階段 20：scoped application credentials（credential ↔ allocation 多對多）
- [x] 完成（2026-06-05）— 憑證升為可命名應用 key，scope = 一組分配；CredentialAllocation join（migration 0017）；既有 token 零回歸（scope 只含一筆的特例）。

### 階段 21：憑證 UI 術語與層級收斂
- [x] 完成（2026-06-05）— 統一「應用金鑰」、單一管理處、可改名；分配詳情頁金鑰區降唯讀 + 顯示連坐範圍。

### 階段 22：會員介面分頁化 + 金鑰/分配概念釐清
- [x] 完成（2026-06-05）— 頂部導覽拆 金鑰/分配/用量；精簡儀表板 + 一句白話解釋。

### 階段 23：模型目錄 ↔ LiteLLM 登錄表對接
- [x] 完成（2026-06-08）— LiteLLM 當建議來源（來源標記 + 匯入快照，migration 0018）；PriceList 仍是計費真理、採納 = append。

### 階段 24：模型目錄 admin 體驗整合 + 充分利用 LiteLLM
- [x] 完成（2026-06-08）— 模型詳情頁為單一中樞（每欄來源徽章、檢查更新前移、退役硬編價格範本、唯讀原始面板）。

### 階段 25：responses 支援判斷（實測 + 手動雙來源）
- [x] 完成（2026-06-08）— 移除「從 mode 推導 responses」latent bug，三軸解耦；runtime 軟化事前閘門（唯一事前擋 = admin 手動 blocked）。

### 階段 26：admin 依模型種類一鍵測試模型
- [x] 完成（2026-06-08）— 依 model_kind 打對應最小真實呼叫；會計費種類確認後才打；只寫 audit 不寫成員 CallRecord。

### 階段 27：應用分頁（應用目錄）—— Codex 為第一個應用
- [x] 完成（2026-06-09）— 應用卡（相容分配數 + 一鍵設定 + 建金鑰捷徑預過濾）。

### 階段 28：應用商店化
- [x] 完成（2026-06-09）— tile 格狀 + 詳情頁 + 主畫面智能推薦（純前端）。

### 階段 29：多端點開放 + 計費一般化
- [x] 完成（2026-06-11）— embedding/OCR/圖片/rerank/TTS/STT 逐一開；計費一般化（migration 0019 純加欄，NULL⇒token 零回歸）。

### 階段 30：管理員成員管理批次化 + 刪除人體工學
- [x] 完成（2026-06-10）— 成員安全刪除（ORM 顯式連帶、孤兒用量保留）+ 批次刪除/預建。

### 階段 31：統一端點架構（資料驅動 registry）+ 全端點覆蓋
- [x] 完成（2026-06-11）— engine/endpoint_spec/registry 三件；遷移 5 端點測試零改；補 moderation/search/image_edit。

### 階段 32：即時字幕端點 `/v1/realtime`
- [x] 完成（2026-06-12）— 直連供應商 WS 薄 relay（不經 litellm）；按秒/分計費、旁路週期 re-check 撤回。

### 階段 33：成本制配額（跨端點統一額度上限）
- [x] 完成（2026-06-13）— 每分配每月 USD 花費上限（migration 0020 加 nullable 欄），與 token 上限並存取較嚴、不進池。

### 階段 34：「如何呼叫」可發現性重設計
- [x] 完成（2026-06-27）— 金鑰為入口、應用為總站、model 下拉填 slug；`ApiUsageExample` 單一共用元件。

### 階段 35：供應鏈 — starlette / FastAPI major bump
- [x] 完成（2026-12-29，ccsh 上線）— FastAPI 0.169 起已支援 starlette 1.x，不必等 FastAPI 1.x；升版後 `.trivyignore` 清空，
  且映像檔改為掃描通過才推送。

### 階段 36：OpenAI 相容 `/v1/models` + Copilot 上卡
- [x] 完成（2026-06-28）— `GET /v1/models`（依金鑰 scope、id = 正規 slug 原樣可呼叫）+ Copilot 卡真機驗證 + 一鍵帶出設定。

### 階段 37：會員 IA 重排——凸顯「應用」（第一刀）
- [x] 完成（2026-06-28）— 導覽序 儀表板→應用→目錄→分配→用量→金鑰（純重排、路由不變、桌機+手機同步）。

### 階段 38：Codex 安裝體驗硬化
- [x] 完成（2026-06-29，三平台真機驗收）— 既有登入殘留 `codex logout` + config 整檔覆寫 + 動檔先備份 + 桌面版關閉提醒 + 一鍵還原。

### 階段 39：配額池設定移到前端
- [x] 完成（2026-06-29，三平台真機驗收）— T/保底由 Helm 搬到 DB 單例（migration 0021）+ admin 可編輯 + 近月用量建議值。

### 階段 40：異常偵測 v2
- [x] 完成（2026-07-02）— 稀疏 baseline 退絕對門檻；偵測設定搬 DB 單例（anomaly_config，migration 0022）；admin 可自助暫停/關閉自動隔離。

### 階段 41：本地登入允許以帳號（非 email）登入
- [x] 完成（2026-07-02）— email 在本地登入只是未驗證識別碼 → 放寬成自由帳號（重用 members.email 欄、零 migration）；只放寬 local、OIDC 一律 email。

### 階段 42：用量可觀測性 v2——逐筆記錄
- [x] 完成（2026-07-03）— 逐筆輸出補 cost_usd/quantity/unit（未定價⇒null）+ admin `GET /admin/records` + 共用 `<PerCallScatter>`；零 migration。

### 階段 43：第一方網頁 app 的 OAuth（Authorization Code + PKCE）
- [x] 完成（2026-08-25，ccsh 上線）— consent → code → token 換既有 Credential；first-party、無 secret/refresh；redirect 白名單改 admin 可編 DB 單例（lazy-seed，migration 0024/0025）。

### 階段 44：帳號管理批次 + 篩選（成員 + 分配）
- [x] 完成（2026-08-25，ccsh 上線）— 篩選 × 全選（篩選後集合）× 批次（per-item 獨立交易 + 逐筆 result）；成員與分配皆套；無 migration。
