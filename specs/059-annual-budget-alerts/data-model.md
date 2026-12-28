# Data Model（migration 0028，只加表）

## BudgetConfig `budget_config`（單例，CHECK id = 1）

| 欄位 | 型別 | 規則 |
|---|---|---|
| total_amount | Numeric(14,2) | > 0 |
| currency | String(3) | TWD 或 USD |
| twd_per_usd | Numeric(8,4) | > 0，預設 32 |
| start_date / end_date | Date | 28 天 ≤ 期間 ≤ 731 天 |
| month_weights | JSON | 12 個 0–1000 的整數，總和 > 0 |
| reserve_percent | Integer | 0–50，預設 10 |
| borrow_percent | Integer | 0–100，預設 20 |
| member_daily_alert_usd | Numeric(10,2) NULL | NULL = 自動；否則 > 0 |
| member_alerts_enabled | Boolean | 預設 true |
| updated_at / updated_by | | 稽核 |

沒有列 = 未設定。

## BudgetDay `budget_days`（主鍵 day，台灣日期）

state、allotment_usd、spent_usd、forecast_usd（可空）、would_affect、alerted_members、updated_at。同一天重跑則更新。

## SpendingAlert `spending_alerts`

id、member_id（FK，CASCADE；刪除成員時由 ORM 明確刪除）、day、today_usd、reasons（JSON 代碼：expensive_model / long_context / burst）、suggested_model（可空）、emailed（Boolean）、created_at。唯一 (member_id, day)。

## 狀態

ample → tight：連續 3 天 forecast > 額度 × 90%；tight → ample：連續 3 天不超過；任何 → saving：剩餘（含可借用）≤ 主力保留額，維持到月底；跨月重新開始。
