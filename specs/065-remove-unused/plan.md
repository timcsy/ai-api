# Implementation Plan: 清理沒有作用的功能

**Branch**: `065-remove-unused`（直接在 main） | **Date**: 2026-12-29 | **Spec**: [spec.md](./spec.md)

## Summary

一次上線，只刪程式，不動資料庫。模型定義（資料表對應）保留，所以上一版可以直接退回。

## Technical Context

**Language/Version**: Python 3.11+；TypeScript strict、React 19
**Primary Dependencies**: 不變，不新增套件
**Storage**: 無 migration
**Testing**: pytest、vitest；上線前後比對每人可用的模型
**Project Type**: web application
**Constraints**: 新舊程式在部署期間並存；退回上一版不需處理資料
**Performance Goals**: 每次呼叫少一次查詢（領取鎖定）

## Constitution Check

| 原則 | 結果 |
|---|---|
| I 測試先行 | 通過：先寫「舊路徑不存在」與「撤回仍有效」的測試 |
| II 契約優先 | 通過：移除的路徑列在下表 |
| III 整合測試 | 通過 |
| IV 可觀測性 | 通過：舊事件仍可查看，名稱保留 |
| V 簡潔 | 通過：只減不增 |

## 移除的路徑

| 路徑 | 轉到 |
|---|---|
| `/admin/quota-pool/*`（端點） | 無；404 |
| `/admin/source-restrictions*`（端點） | 無；404 |
| `/admin/self-service-locks*`（端點） | 無；404 |
| `/me/claimable-models`（端點） | 無；404 |
| 頁面 `/admin/observability/quota`、`/admin/quota-pool` | `/admin/observability/budget` |
| 頁面 `/admin/observability/rebalance*`、`/admin/rebalance-log*` | `/admin/observability/budget` |

`PATCH /admin/catalog/models/{slug}/self-service`（開放給成員使用）仍在使用，保留。

## 決定（research）

1. **撤回的判斷不再看領取鎖定**：線上沒有「自行開始使用、被撤回、又沒有鎖定」的紀錄，因此改為「撤回就是擋下，直到重新授權」。
   撤回時仍寫入鎖定，因為上一版靠它擋人；第二部分刪表時一起移除。
2. **資料表對應保留**：`test_schema_matches_models` 比對兩者；要刪表時再一起刪。
3. **配額鎖定的開關移除**：它只影響重分配。欄位照寫，供上一版使用。
4. **來源限制**：上線前再查一次筆數；不是 0 就停止，因為移除等於放寬限制。

## Project Structure

刪除：`api/quota_pool.py`、`services/quota_pool.py`、`services/self_service.py`、`cli/run_rebalance.py`、
`cronjob-rebalance.yaml`、`routes/admin/quota-pool.tsx`、`routes/admin/rebalance-log.tsx` 與對應測試。
修改：`auth/policy.py`、`api/auth.py`、`api/join.py`、`api/admin_access.py`、`services/access_control.py`、`services/access.py`、
`api/admin_self_service.py`、`api/me.py`、後台選單與轉址。
