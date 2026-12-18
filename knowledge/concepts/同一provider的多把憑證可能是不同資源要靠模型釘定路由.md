# 同一 provider 的多把憑證可能是「不同資源」，要靠模型釘定路由，別盲目輪詢

**可判斷主張**：拿一段「同 provider 有多把憑證、怎麼選一把來呼叫」的邏輯問「它有沒有假設這些憑證**可互換**
（純 round-robin 負載分散）？還是承認它們**可能是不同後端資源（各有不同 deployment）**、並讓每個模型釘定到
真正有它的那把？」——承認後者、且提供「模型→憑證」釘定,屬這個概念；只做 round-robin、把多把 key 當同一池,
就是反例（會間歇 404）。

## 一句話

多把同 provider 憑證 ≠ 可互換的同一服務；它們常是**不同資源**（Azure 不同 endpoint、各有各的 deployment）。
模型要**釘到擁有它的那把憑證**（`model_catalog.provider_credential_id`），未釘才退回 round-robin。

## 為什麼是它（剪枝力）

- ccsh 有兩把 azure：`CCSH-Azure`(eastus2) 與 `ccsh2025`,**deployment 不重疊**。`get_next()` 純 round-robin
  會把 `gpt-6-luna` 的請求派到沒有它的資源 → **間歇 `404 DeploymentNotFound`（「重試就好」）**。這推翻了
  history 010 當時「多把 key＝round-robin 負載分散就好」的假設（見 `history/011`）。
- 釘定：`model_catalog.provider_credential_id`（migration 0026,nullable；null＝維持 round-robin,零回歸）。
  preflight 用 `resolve_active_by_id` 解析被釘的那把,未釘退回 `get_next()`。
- ⚠️ **不只正式呼叫路徑要尊重 pin,後台「測試模型/測試 responses」也要**——它們原本各自用 round-robin,
  導致釘好的模型測試時仍間歇 404。共用一個 pin-aware 解析（`resolve_credential_for_model`）。
- **transient 404 不可當 client 4xx**：`404 DeploymentNotFound` 是暫時/設定面,**維持 502** 讓 client 重試、
  也進 burst 告警；若透傳成 404,Codex 這類 client 會直接放棄（見那條反應式降級 concept 的「分辨誰的錯」）。
- **副作用：跨資源加密內容不相容**。Responses API 的 reasoning/項帶**加密內容,綁產生它的 deployment/org**。
  一旦不同模型釘不同資源,同對話切模型＝換資源 → 新資源解不開前資源的加密項 → `400 invalid_encrypted_content`
  （開新對話沒舊加密項故正常）。緩解走「反應式降級第三路徑②」：丟 reasoning + 剝 `encrypted_content` 重試。
  這是 pin 的**內在代價**,不是 bug——釘定換來正確路由,就要吞下跨資源狀態不可攜。

## 投影到三觀點

- **principles**：原則 7（provider-agnostic、資料驅動、實測勝於臆測——「哪把資源有哪個 deployment」靠實查 Azure
  `/deployments`、不靠臆測）；可追蹤性（歸戶到正確資源）。
- **vision**：〈架構〉前置 pipeline 的 credential 解析段；多 provider／多資源路由。
- **history**：`history/011-多provider憑證從round-robin到每模型釘資源.md`（因果轉變）；接 `010`（熱列鎖事故）、
  `006`（憑證↔分配 MxN）。

## 指回

- `concepts/gateway轉發任意參數就要有drop和inject兩條降級路徑.md`（transient 404 維持 502；加密內容的反應式剝除）
- `concepts/憑證是應用金鑰其單位是分配而非token.md`（憑證/分配層；此處談的是 provider 端憑證選擇,不同層）
- 業界對照：litellm 的 `encrypted_content_affinity`（多區負載分散時把 follow-up 導回同 deployment）——同根問題,
  但那是「同模型黏同資源」,跨模型切換仍須剝除,無法靠 affinity 解。
