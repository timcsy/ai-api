# API

- `PUT /admin/budget`、`/preview`：Config 增加六個欄位。Overview 增加 `advanced_limit_usd`、`exhausted`、`in_force: {advanced_allowance_usd, topup_max_usd, member_daily_cap_usd}`。
- `GET /admin/budget` 增加 `topups: [{member, amount_usd, purpose, created_at}]`（本月）、`unpriced_models: string[]`。
- `GET /me/spending` 增加 `allowance: {state, limit_usd, used_usd, topup_max_usd, topups_left} | null`（未啟用為 null）。
- `POST /me/budget/topups` `{amount_usd, purpose}` → 201 回傳 allowance；409 `topup_unavailable`（附原因）；422 格式。
- 模型呼叫被拒：403，code `budget_limited`。
