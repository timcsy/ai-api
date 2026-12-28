# Implementation Plan: 年度預算與提醒——影子模式

**Branch**: `059-annual-budget-alerts` | **Date**: 2026-12-29 | **Spec**: [spec.md](./spec.md)

## Summary

一份資料庫單例設定，加上一組純函式：輸入設定、每日花費序列、現在時間，輸出額度／狀態／預測。頁面、預覽與每小時排程共用同一組函式。排程另寫每日紀錄、寄出狀態改變通知與個人提醒。呼叫路徑（proxy）完全不動。

## Technical Context

**Language/Version**: Python 3.11+；TypeScript strict + React 19
**Primary Dependencies**: 皆既有，不新增套件
**Storage**: PostgreSQL／SQLite；migration `0028` 新增三張表，不改既有表
**Testing**: pytest（純函式單元、API contract、Postgres migration 與排程 integration）、vitest
**Project Type**: web（後端 + 前端 + Helm CronJob）
**Performance Goals**: 總覽只需一次依日×模型彙總與一次依成員彙總的查詢
**Constraints**: 不觸碰 `src/ai_api/proxy/`；公開 repo 不寫真實金額
**Scale/Scope**: 數百位成員、每年數十萬筆呼叫紀錄

## Constitution Check

| 關卡 | 結果 |
|---|---|
| 測試先行 | 通過：每個 story 先寫測試並確認失敗 |
| 單一真理 | 通過：角色與倍數只問 `model_roles`；狀態由設定與呼叫紀錄重算，每日紀錄只供回顧與偵測改變 |
| 資料勝於程式 | 通過：數字全在設定，無模型名稱 |
| 隱私 | 通過：每日紀錄只存人數；提醒只回給本人 |
| 簡單 | 通過：沿用寄信、稽核、CronJob；不做訊息佇列 |

設計後複查：無違反。

## Project Structure

```text
src/ai_api/models/budget.py              # BudgetConfig, BudgetDay, SpendingAlert
alembic/versions/0028_annual_budget.py
src/ai_api/services/budget_math.py       # 純函式：額度、狀態、預測、受影響人數
src/ai_api/services/budget.py            # 讀寫設定、查花費、總覽、每日紀錄與狀態通知
src/ai_api/services/spending_alerts.py   # 個人判斷、原因、寄信
src/ai_api/services/notifier_email.py    # 狀態通知樣板、寄給單一成員的函式
src/ai_api/api/admin_budget.py           # GET/PUT /admin/budget、POST /admin/budget/preview
src/ai_api/api/me.py                     # /me/spending 加 alert
src/ai_api/cli/run_budget_check.py
deploy/helm/ai-api/templates/cronjob-budget.yaml
frontend/src/routes/admin/budget.tsx
frontend/src/components/spending-card.tsx
```
