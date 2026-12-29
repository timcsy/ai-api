# API 變更

- `/v1/*`：`model_mismatch`（403）只在模型不存在、沒有開放給該成員，或服務型金鑰超出範圍時出現；訊息列出可用模型，不透露隱藏模型。
  被暫停／隔離／收回沿用 `allocation_paused`／`allocation_quarantined`／`allocation_revoked`。
- `/v1/*` 金鑰到期或久未使用停用：401 `key_expired`，訊息請對方重新登入；無效金鑰與停用帳號仍為 401 `unauthorized`。
- `GET /v1/models`：回傳這把金鑰實際能呼叫的模型。
- `POST /me/device/{code}/approve`：`{ "computer": "public" | "own" }`；舊的 `allocation_ids` 可省略、忽略不報錯。
- `GET /me/device/{code}`：新增 `suggested_computer`。
- `POST /me/credentials`：`{ "name" }` 即可，`allocation_ids` 可省略。
- 金鑰輸出新增 `kind`、`expires_at`、`disabled_at`、`idle`（90 天沒用）。
- `POST /admin/members/{id}/credentials/{credential_id}/restore`：恢復被自動停用的金鑰，寫稽核。
- `POST /me/allocations`（領取）：保留，行為不變，成員介面不再使用。
