# Data Model

## model_catalog（加欄，migration `0027_model_role`）

| 欄位 | 型別 | 規則 |
|---|---|---|
| `role` | `VARCHAR(16)` 可空 | `everyday`、`advanced` 或空（未分類，視為 advanced） |
| `is_install_default` | `BOOLEAN NOT NULL DEFAULT false` | 設定時清除其他列；角色改為非主力時清除 |

設為預設的條件：角色 everyday、`status = active`、Responses 可用性不是 `unavailable`。
有效預設在讀取時以同樣條件判斷，全系統最多一個。

## 個人花費摘要（不儲存）

由 `call_records`（成功）經 `allocations.member_id` 彙總：今天、本月、各模型本月花費、占全校百分比、是否含未定價。
