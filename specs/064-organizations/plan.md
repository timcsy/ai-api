# Implementation Plan: 多組織

**Branch**: `064-organizations`（直接在 main 上分段提交） | **Date**: 2026-12-29 | **Spec**: [spec.md](./spec.md)

## Summary

三次上線，每次可單獨退回：

- **A 隔離與組織管理者**（US1、US2）：組織的建立與停用、管理者身分、後台逐一開放並自動過濾。
- **B 預算上限**（US3）。
- **C 規則、換組織、模型限定**（US4、US5、US6）。

A 上線後先不建立第二個組織；三段都完成且維護者確認經費與合約後才開放。

## Technical Context

**Language/Version**: Python 3.11+；TypeScript strict、React 19、Vite 6

**Primary Dependencies**: FastAPI、SQLAlchemy 2.x async、Alembic、Pydantic v2；TanStack Query、shadcn/ui。不新增套件。

**Storage**: PostgreSQL（正式）、SQLite（測試）；migration `0035`（A）、`0036`（B）、`0037`（C），只新增

**Testing**: pytest、vitest；真 Postgres 上驗證自動過濾；本機展示環境逐頁量測

**Target Platform**: 既有叢集

**Project Type**: web application

**Performance Goals**: 沒有上限的組織，每次呼叫不增加查詢；有上限的組織只多一次有索引的加總

**Constraints**: 只有一個組織時行為與畫面不變；上一版程式在新結構下仍能運作

**Scale/Scope**: 預期少於 20 個組織、數百位成員

## Constitution Check

| 原則 | 結果 |
|---|---|
| I 測試先行 | 通過：隔離測試先寫，逐一走訪所有後台路徑 |
| II 契約優先 | 通過：見 contracts/api.md；既有端點只加欄位 |
| III 整合測試 | 通過：自動過濾在 SQLite 與 Postgres 都測 |
| IV 可觀測性 | 通過：組織相關變更都寫稽核；稽核紀錄加上組織 |
| V 簡潔 | 通過：不做組織巢狀、不做多重組織身分、不做通用權限系統 |

設計後重查：結果不變。

## Project Structure

```text
src/ai_api/
├── org_scope.py                 # 新：連線層的組織過濾與寫入檢查
├── models/organization.py       # 加欄；OrgRule（C）
├── services/organizations.py    # 新：建立、停用、管理者、換組織
├── services/org_budget.py       # 新（B）：上限與已用
├── services/org_rules.py        # 新（C）
├── api/deps.py                  # AdminScope
└── api/admin_organizations.py   # 新：只限平台管理者
frontend/src/routes/admin/organizations.tsx、organization-detail.tsx
tests/contract/test_org_isolation.py、tests/integration/test_org_scope_postgres.py
```
