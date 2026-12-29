# Data Model

## organizations（新）
`id` String(26) PK；`name` String(128) 必填；`created_at`。migration 建立一筆：id `default`、名稱「預設組織」。

## members
`org_id` String(26) FK organizations，必填，資料庫預設 `default`。

## call_records（四欄都可為空，不加外鍵以免刪成員時動到歷史）
| 欄位 | 說明 |
|---|---|
| `org_id` String(26) | 補寫：由分配 → 成員 |
| `member_id` String(26) | 同上；索引 `(member_id, started_at)` |
| `credential_id` String(26) | 只有新紀錄；舊紀錄為空 |
| `allowance_source` String(16) | `personal`／`service` |

## credentials（0031）
| 欄位 | 說明 |
|---|---|
| `kind` String(16)，可空 | `public_device`／`own_device`／`program`；空＝切換前的舊金鑰 |
| `expires_at`，可空 | 只有 `public_device`：建立後 12 小時 |
| `disabled_at`，可空 | 系統因久未使用停用；管理員可恢復 |

舊金鑰：名稱以 Codex 開頭者補成 `own_device`；服務型不變；其餘保持空。

## 自動停用規則（每日）
未撤銷、未停用、不含服務型分配，且符合其一：
1. `own_device` 且最後使用（沒用過則建立）早於 90 天前。
2. `kind` 為空、從未使用、建立早於 90 天前。
