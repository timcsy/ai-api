# Implementation Plan: 開放模型直接可用，並為組織與額度打地基

**Branch**: `061-open-access-foundation` | **Date**: 2026-12-29 | **Spec**: [spec.md](./spec.md)

## Summary

「能不能用這個模型」集中到一個新服務 `services/access.py`，轉發、模型清單、錯誤訊息都只問它。第一次使用某個開放的模型時，
在背景自動建立現有的「分配」資料並連到金鑰，因此舊版程式退回後仍能運作。呼叫紀錄加上組織、人、金鑰、額度來源四欄。
金鑰加上種類與到期日。分兩次上線：A 存取與帳目（US1–5）、B 登入與金鑰（US6）。

## Technical Context

沿用既有技術，不新增套件。migration `0030`（A）與 `0031`（B）只新增；新欄位都可為空或有資料庫端預設值，舊版程式照常寫入。

## Constitution Check

| 關卡 | 結果 |
|---|---|
| 測試先行 | 通過：每個故事先寫失敗的測試 |
| 契約優先 | 通過：見 contracts/api.md |
| 外部依賴整合測試 | 通過：migration 與併發在真 Postgres 驗證 |
| YAGNI | 通過：群組額度表、組織管理畫面、可調天數都不先做 |
| 原則 3 即時撤回 | 通過：每次呼叫查現況；到期用時間比較，不靠排程 |
| 原則 5 單一路徑 | 通過：清單與實際呼叫共用 `access.py` |

設計後複查：通過。

## Structure

```text
alembic/versions/0030_open_access.py、0031_key_lifetime.py
src/ai_api/models/organization.py                 # 新
src/ai_api/models/{member,credential,call_record}.py
src/ai_api/services/access.py                     # 新：可用模型、解析、首次使用
src/ai_api/services/key_upkeep.py、cli/run_key_upkeep.py   # 新：歸戶補寫、久未使用停用
src/ai_api/services/{allocations,records,device_flow}.py
src/ai_api/proxy/{preflight,models,router,responses,engine,realtime}.py
tests/unit/test_module_boundaries.py              # 新：跨界清單只能減少
deploy/helm/ai-api/templates/cronjob-key-upkeep.yaml
frontend: device-authorize、app-credentials-card、catalog、catalog-detail
```
