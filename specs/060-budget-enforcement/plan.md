# Implementation Plan: 自動調節

**Branch**: `060-budget-enforcement` | **Date**: 2026-12-29 | **Spec**: [spec.md](./spec.md)

## Summary

每小時的計算（059）多算「進階額度」並寫進每日紀錄。呼叫前的共用檢查 `run_preflight` 多一步，讀快取一分鐘的政策；開關關閉時只比現在多一次每分鐘的讀取。加額是一張新表加一個端點。

## Technical Context

沿用既有技術，不新增套件。migration `0029`：`budget_config` 加 6 欄、`budget_days` 加 2 欄、新表 `budget_topups`；只加不改。

## Constitution Check

| 關卡 | 結果 |
|---|---|
| 測試先行 | 通過 |
| 單一真理 | 通過：影子人數與正式執行共用同一條額度算式；角色只問 `model_roles` |
| 一個執法點 | 通過：所有端點都經過 `run_preflight` |
| attenuation（原則 4） | 通過：加額受管理員設定的總量限制 |
| 不中斷服務 | 通過：讀不到或過期時放行並記錄 |

## Research

- **每小時算、每次呼叫只讀結果**：彙總全校花費不能放在呼叫路徑。代價是年度上限最多晚一小時。否決：每次呼叫即時加總全校。
- **HTTP 403 而非 429**：Codex 遇到 429 會自動重試，浪費時間且看不到原因；與既有額度拒絕一致。
- **加額併發**：鎖住設定列再檢查總量。
- **讀取失敗放行**：預算是軟性風險，全校中斷是硬性損害。
- **不擋未定價模型的開關**：只在頁面警告；啟用後直接拒絕，避免變成無限使用的漏洞。

## Structure

```text
alembic/versions/0029_budget_enforcement.py
src/ai_api/models/budget.py              # 欄位、BudgetTopup
src/ai_api/services/budget_math.py       # fair_share_level
src/ai_api/services/budget.py            # 進階額度、受影響人數、每日紀錄
src/ai_api/services/budget_gate.py       # 政策快取、check()、加額
src/ai_api/proxy/preflight.py            # 一處呼叫
src/ai_api/api/me.py、admin_budget.py
frontend: routes/admin/budget.tsx、components/spending-card.tsx、advanced-allowance.tsx
```
