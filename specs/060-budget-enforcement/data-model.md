# Data Model（migration 0029，只加）

- `budget_config`：enforce（Boolean，預設 false）、advanced_allowance_usd（NULL=自動，>0）、topup_max_usd（NULL=同額度，>0）、topup_max_count（0–20，預設 2）、topup_pool_percent（0–100，預設 15）、member_daily_cap_usd（NULL=自動，>0）
- `budget_days`：advanced_limit_usd、allowance_usd、daily_cap_usd（當時實際採用的數字；NULL=舊資料）、exhausted（Boolean，預設 false）
- `budget_topups`：id、member_id（FK CASCADE，ORM 明確刪除）、month（當月一號）、amount_usd、purpose（5–200 字）、created_at；索引 (month, member_id)
- `CallOutcome.rejected_budget`、`AuditEventType.budget_topup`（VARCHAR，不需改表）
