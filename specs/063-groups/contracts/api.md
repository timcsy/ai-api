# 介面契約

錯誤格式沿用 `{"error": {"code", "message"}}`。金額為美元數字，時間為 ISO 8601。

## 平台管理者 `/admin`
| 方法 | 路徑 | 說明 |
|---|---|---|
| GET | /admin/groups | 列表：成員數、管理者數、期間、總額度、已用、承諾合計 |
| POST | /admin/groups | 建立 |
| GET / PATCH / DELETE | /admin/groups/{id} | DELETE 需 `?confirm=true`，否則 409 並回傳影響 |
| GET | /admin/groups/{id}/impact | 刪除後誰會增加或失去哪些模型 |
| POST | /admin/groups/{id}/members | `{member_ids[], is_manager}`；清除移出紀錄 |
| DELETE | /admin/groups/{id}/members/{member_id} | 記為手動移出 |
| GET | /admin/members/{id}/groups | 單一成員的群組與如何加入 |
| POST | /admin/members/bulk-groups | `{member_ids[], add[], remove[]}`，群組 id |
| GET / POST | /admin/join-rules | |
| PATCH / DELETE | /admin/join-rules/{id} | |
| POST | /admin/join-rules/preview | 規則內容 → `{matched, joining, already_in, taken_out, members[]}`（members 為將加入的人）；不寫入 |
| POST | /admin/join-rules/{id}/apply | 套用到既有成員 |
| DELETE | /admin/join-rules/{id}/members | 移出由這條規則加入的人 |
| POST | /admin/join-rules/draft（C） | `{description}` → `{rules[], questions[]}`；不寫入 |
| GET | /admin/join-rules/writer（C） | `{model}`：會由哪個模型處理；沒有設定時是 null |
| POST | /admin/groups/suggest（C） | `{roster, consent: true}` → `{groups[], unplaced[], unknown[], questions[]}`；找不到帳號的行不送出；不寫入 |
| POST | /admin/members/{id}/make-permanent（B） | 暫時帳號轉一般成員 |

`PATCH /admin/catalog/models/{slug}/access` 改收 `allowed_groups`、`denied_groups`；影響預覽端點同步改用群組。
`/admin/tags*`、`/admin/tag-rules*`、`/admin/members/{id}/tags*` 移除。

## 群組管理者 `/me/groups`（B）
掛在 `/me`、`/auth` 底下，正式環境的轉送規則就不用改；`/groups`、`/join` 留給網頁。
| 方法 | 路徑 | 說明 |
|---|---|---|
| GET | /me/groups | 我管理的群組；`can_open` 說明能否自行開設與上限 |
| POST | /me/groups | 自行開設；受上限約束 |
| GET | /me/groups/{id} | 期間、額度、名單、群組內每人用量 |
| PATCH | /me/groups/{id} | 只能改名稱、說明；自行開設者另可縮短期間 |
| GET / POST | /me/groups/{id}/codes | `{max_uses, expires_at}` |
| DELETE | /me/groups/{id}/codes/{code_id} | 停用；`?remove_joined=true` 一併移出由它加入的人 |
| DELETE | /me/groups/{id}/members/{member_id} | |
| POST | /me/groups/{id}/members/{member_id}/password | 只限暫時帳號，且所有有效群組都由本人管理；回傳一次性新密碼並登出該帳號 |
- 不是管理者一律 404。回應不含金鑰、email 以外的登入資訊、群組外用量。

## 參加者（B）
| 方法 | 路徑 | 說明 |
|---|---|---|
| POST | /auth/join/check | `{code}` → `{group, ends_at, new_accounts}`；無效 404，同一來源失敗過多 429 |
| POST | /auth/join | 已登入：加入群組 |
| POST | /auth/join/account | 未登入：`{code, display_name, password}` → 201 `{login_name}` 並登入 |

## GET /me/spending（B 擴充）
`quota` 增加 `sources: [{kind: "personal"|"group", name, percent, expires_on, note}]`；`status` 增加 `stopped`（暫時帳號用完或到期）。原欄位不變。
