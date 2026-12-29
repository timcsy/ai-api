# Implementation Plan: 簡化介面與單一用量百分比

**Branch**: `062-simple-interface` | **Date**: 2026-12-29 | **Spec**: [spec.md](./spec.md)

## Summary

把「進階模型額度」改成「每人每月額度」，涵蓋所有模型，月初依當月預算算定，月內只增不減；首頁百分比與實際限制共用同一個計算。
模型目錄改以本人典型的一天估算台幣。使用者剩三個入口，管理員剩四個入口；管理頁網址不動，只重新分組。
分四次上線，每次可單獨退回：A 額度與首頁、B 目錄估算、C 入口與用詞、D 幣別切換。

## Technical Context

沿用既有技術，不新增套件。migration `0032` 只在 `budget_days` 加一個可為空的欄位；舊版程式照常運作。
估算只讀近 30 天呼叫紀錄（既有索引 `idx_callrecord_member_time`），全體典型值快取。

## Constitution Check

| 關卡 | 結果 |
|---|---|
| 測試先行 | 通過：每部分先寫失敗的測試 |
| 契約優先 | 通過：見 contracts/api.md |
| 外部依賴整合測試 | 通過：migration 與額度在真 Postgres 驗證 |
| 可觀測性 | 通過：每日額度留在 `budget_days`；管理員改額度沿用既有稽核 |
| YAGNI | 通過：不做個人化額度表、不做可調觀察天數、不搬管理頁網址 |

設計後複查：通過。

## Structure

```text
alembic/versions/0032_monthly_quota.py
src/ai_api/models/budget.py                       # BudgetDay.quota_usd
src/ai_api/services/budget.py、budget_gate.py      # 額度計算、限制、百分比
src/ai_api/services/habits.py                     # 新：典型的一天與估算
src/ai_api/services/{spending,model_roles}.py     # 回傳額度；移除 cost_multiple
src/ai_api/api/{me,catalog}.py
frontend/src/components/quota-bar.tsx、member-overview.tsx、app-shell.tsx、money.tsx
frontend/src/routes/start.tsx、dashboard.tsx、catalog*.tsx、routes/admin/*
frontend/src/lib/{money,admin-sections,legacy-redirects}
```
