# 端點

既有前綴不變，正式環境的轉送設定不需修改。

## 只限平台管理者（新）
| 方法與路徑 | 用途 |
|---|---|
| `GET /admin/organizations` | 清單：人數、管理者、上限、已用 |
| `POST /admin/organizations` | `{name}` |
| `GET /admin/organizations/{id}` | 詳情，另附平台總額、分給各組織的合計、其他人已用 |
| `PATCH /admin/organizations/{id}` | `{name?, disabled?, limit_usd?, when_used_up?}` |
| `POST /admin/organizations/{id}/admins` | `{member_id}`；必須是該組織成員 |
| `DELETE /admin/organizations/{id}/admins/{member_id}` | |
| `GET /admin/members/{id}/move?org_id=` | 預覽：離開的群組、模型增減（C） |
| `POST /admin/members/{id}/move` | `{org_id}`（C） |
| `GET/POST/PATCH/DELETE /admin/org-rules…`、`POST /admin/org-rules/preview`、`GET /admin/org-rules/suggestions` | （C） |

## 組織管理者自己的組織（新）
| 方法與路徑 | 用途 |
|---|---|
| `GET /admin/organization` | 名稱、上限、已用、預計用完的日子、每月額度；不含平台總額 |
| `PATCH /admin/organization` | `{member_quota_usd}`（B） |
| `POST/DELETE /admin/organization/admins…` | 指定或取消同組織的管理者 |

## 開放給組織管理者的既有端點
結果自動限於自己的組織；其他組織的編號回應 404。

- 成員：清單、單人、新增、批次新增、修改（不含 `is_admin`）、批次停用、批次分組、所屬群組、登入狀態的查看與登出、轉成一般成員。
- 群組：全部，含加入碼與總額度；`group-budget` 改回報組織的剩餘。
- 群組規則：全部，含一般語言描述與名冊分組。
- 用量、呼叫紀錄、稽核紀錄、事件種類。
- 金鑰：清單、停用、恢復。
- 其餘一律 403 `not_admin`。

平台管理者的清單端點都可加 `?org_id=`。

## 既有回應加欄位
- `GET /auth/me`：`is_org_admin`、`org_name`；後者只在組織超過一個時提供。
- 成員與群組：`org_id`；名稱由平台管理者的組織清單對照，組織管理者只有一個組織，不需要。

## 錯誤
| 代碼 | 狀態 | 情況 |
|---|---|---|
| `org_disabled` | 403 | 組織已停用 |
| `org_used_up` | 429 | 組織達到上限（沿用既有額度錯誤的格式） |
| `no_limit` | 409 | 沒有上限的組織設定每月額度 |
| `wrong_org` | 409 | 用其他組織的加入碼 |
| `default_org` | 409 | 停用預設組織 |
