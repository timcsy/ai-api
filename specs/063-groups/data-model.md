# 資料模型（migration 0033、0034，全部是新增）

## groups
| 欄位 | 規則 |
|---|---|
| id | ULID |
| org_id | 預設組織；(org_id, name) 唯一 |
| name | 1–64 字，去頭尾空白，可中文 |
| note | 可空，500 字內 |
| starts_at / ends_at | 可空；都有時 ends_at > starts_at |
| total_usd | 可空；> 0 |
| share_usd | 可空；> 0 且不大於 total_usd |
| open_max_usd / open_max_count | 可空，須同時設定；> 0。成員可自行開設群組的上限 |
| opened_by | 可空；自行開設者的帳號 id |
| created_at / created_by | 必填 |

## group_members（主鍵 group_id + member_id）
| 欄位 | 規則 |
|---|---|
| is_manager | 預設 false |
| source | manual / rule / code / tag（由標籤轉換） |
| source_id | 可空；規則或加入碼 id |
| share_usd | 可空；加入時定下，之後只能調高到不低於已用 |
| added_at / added_by | 必填 |
| removed_at / removed_by | 可空；有值＝不在群組，且規則不得加回 |

## join_codes（B）
| 欄位 | 規則 |
|---|---|
| id, group_id | |
| code_hash | 唯一 |
| code_enc | 加密內容，只給該群組管理者顯示 |
| max_uses | 1–1000 |
| uses | ≤ max_uses；加入時鎖定該列後遞增 |
| expires_at | 必填；不晚於群組結束時間 |
| disabled_at | 可空 |
| created_at / created_by | |

## join_rules
| 欄位 | 規則 |
|---|---|
| id, name | |
| conditions | JSON：`everyone`，或 `signin`（google/password）、`email_domain`、`email_suffix`、`name_starts`、`name_ends`、`name_contains`、`name_pattern`、`login_pattern`；至少一項，全部符合才算 |
| group_ids | JSON，1–10 個，須存在 |
| description | 可空，描述原文，1000 字內 |
| enabled | |
| created_at / created_by / updated_at | |

## 既有資料表加欄
- `model_catalog.allowed_groups`、`denied_groups`：JSON，群組 id。
- `members.is_temporary`：預設 false；`members.expires_at`：可空（B）。
- `call_records.allowance_id`：可空，群組 id（B）；`allowance_source` 增加值 `group`。索引 (allowance_id, member_id)。

## 狀態
- 群組有效：未設開始或已開始，且未設結束或未結束。
- 帳號可用：狀態為啟用，且 `expires_at` 為空或未到。
- 額度有剩：群組有效、群組已用 < total_usd、本人已用 < 本人份額。

## 轉換
1. 每個不重複的標籤（成員標籤、規則、模型存取規則三處的聯集）建立同名群組。
2. 成員標籤 → group_members（source = tag）。
3. 模型的 allowed_tags／denied_tags → 對應群組 id。
4. 標籤規則 → join_rules（見 research R11）。
- 以名稱比對，重複執行不產生重複資料。
