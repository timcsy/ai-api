# Data Model

## BudgetDay（既有 `budget_days`，加一欄）
| 欄位 | 型別 | 規則 |
|---|---|---|
| `quota_usd` | Numeric(14,6)，可為空 | 當天生效的每人每月額度。同一個月內不小於前一天的值。空值＝舊資料列或尚無法計算 |

`advanced_limit_usd`、`allowance_usd` 保留給舊版，繼續寫入與 `quota_usd` 相同的值；階段 50 移除。

## BudgetConfig（既有，不改欄位）
`advanced_allowance_usd` 改作「每人每月額度」的管理員設定值；空值＝由系統計算。調低時下個月生效。

## 不落地的資料
- 典型的一天：`calls, input_tokens, cached_tokens, output_tokens`，每次由近 30 天呼叫紀錄計算。
- 顯示幣別：存在瀏覽器，值為 `TWD` 或 `USD`。
