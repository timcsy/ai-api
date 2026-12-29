# 資料模型

## 0035（A）
| 欄位 | 型別 | 說明 |
|---|---|---|
| `organizations.disabled_at` | 時間，可空 | 預設組織不可設定 |
| `members.is_org_admin` | 布林，預設否 | 只在自己的組織有效；換組織時清除 |
| `members.org_disabled` | 布林，預設否 | 與所屬組織的 `disabled_at` 一致 |
| `join_rules.org_id` | 字串，預設 `default` | 規則的群組必須同組織 |
| `auth_audit_log.org_id` | 字串，可空 | 空值只有平台管理者看得到 |

索引：`members(org_id)`。

不變條件：`group_members` 的成員與群組同組織；`organizations.name` 不可重複。

## 0036（B）
| 欄位 | 型別 | 說明 |
|---|---|---|
| `organizations.limit_usd` | 金額，可空，> 0 | 空值：沒有上限，使用平台的池 |
| `organizations.when_used_up` | `everyday`、`stop`，預設 `everyday` | 暫時帳號一律停止 |
| `organizations.member_quota_usd` | 金額，可空，> 0 | 空值：沿用平台的每月額度 |

索引：`call_records(org_id, started_at)`。

期間：平台年度預算的起訖；沒有設定時為當地曆年。

## 0037（C）
`org_rules`：`id`、`org_id`、`conditions`、`position`、`created_at/by`。條件必須含 `email_domain`，或以 `@`、`.` 開頭的 `email_suffix`。要改就刪除後重新新增。

`model_catalog.org_ids`：組織編號清單，可空。

## 自動過濾的資料表
| 資料表 | 條件 |
|---|---|
| `members`、`groups`、`join_rules`、`org_rules`、`call_records`、`auth_audit_log` | `org_id` 相同 |
| `organizations` | `id` 相同 |
| `allocations`、`credentials`、`sessions`、`group_members`、`budget_topups` | 成員屬於該組織 |
| `join_codes` | 群組屬於該組織 |
