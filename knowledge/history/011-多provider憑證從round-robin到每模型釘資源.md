# 011：多 provider 憑證從「round-robin 負載分散」到「每模型釘定資源」
> 日期：2026-11-11

## 轉移
- 舊（superseded）：同 provider 多把憑證視為**可互換的同一池**,`get_next()` 純 round-robin 選一把。假設寫在
  `history/010` 與 arc8 draft：「多把 key＝負載分散就好,未來量大再加 key」。
- 新：承認多把同 provider 憑證**可能是不同後端資源**（各有不同 deployment）。模型可釘定到擁有它的那把憑證
  （`model_catalog.provider_credential_id`,migration 0026）；preflight 解析被釘憑證,未釘才退回 round-robin。
  後台測試端點也改為尊重 pin。

## 為什麼變
ccsh 新增第二把 azure（`ccsh2025`,與既有 `CCSH-Azure` 的 deployment 不重疊）後,使用者回報「模型與 provider 對
不上」「有時 502/404、重試就好」。實查兩把憑證的 Azure `/deployments` 證實：**兩資源 deployment 幾乎零重疊**,
round-robin 有約一半機率把模型派到沒有該 deployment 的資源 → `404 DeploymentNotFound`。這直接推翻 010 的
「多把 key 可互換」假設——當多把 key 是**不同資源**而非同資源的多把鑰匙時,round-robin 是錯的路由。

**連帶揭露**：① `404 DeploymentNotFound` 原本被包成 502→又一度被改成透傳 4xx,兩者皆錯——它是暫時/設定面,
應維持 502 讓 client 重試。② Responses API 的加密 reasoning 綁 deployment,一旦不同模型釘不同資源,同對話切模型
會 `invalid_encrypted_content`（見 `concepts/同一provider的多把憑證可能是不同資源要靠模型釘定路由.md` 的副作用段）。

## 狀態
✅ 已採用。釘定上線後,實際把全部 azure 目錄模型釘到正確資源（gpt-6.3-astra 等在 CCSH-Azure、gpt-6.1-terra 在
ccsh2025…,以實查 `/deployments` 為準）。已知擴充：同一資源內若真要負載分散（多把同資源 key）,round-robin 仍適用
——pin 與 round-robin 是互補,不是互斥。切模型的加密內容不相容以反應式剝除緩解。
