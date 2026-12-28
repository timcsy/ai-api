# Implementation Plan: 看得到、選得對

**Branch**: `058-model-roles-cost-view` | **Date**: 2026-12-28 | **Spec**: [spec.md](./spec.md)

## Summary

模型目錄加「角色」與「新安裝預設」兩個欄位；角色與相對花費倍數由單一服務計算，成員端各頁共用一個端點與一個標示元件；
Codex 安裝的預設模型改由同一服務挑選；儀表板新增個人花費卡，資料全由既有呼叫紀錄彙總。

## Technical Context

**Language/Version**: Python 3.11+（CI 與正式環境 3.13）；TypeScript strict

**Primary Dependencies**: FastAPI、SQLAlchemy 2 async、Alembic、Pydantic v2；React 19、TanStack Query、shadcn/ui。不新增套件

**Storage**: PostgreSQL（正式）／SQLite（契約測試）；migration `0027`，`model_catalog` 純加兩欄

**Testing**: pytest（unit／contract／integration）、Vitest

**Target Platform**: 單一 k3s 叢集（ccsh）

**Project Type**: web application

**Performance Goals**: 儀表板花費摘要一般情況 1 秒內出現

**Constraints**: 不改變任何呼叫的接受或拒絕；未設定角色時所有既有行為不變

**Scale/Scope**: 約百位成員、十餘個模型

## Constitution Check

| 原則 | 結果 | 說明 |
|---|---|---|
| I. Test-First | 通過 | 任務依序先寫失敗測試 |
| II. 契約優先 | 通過 | `contracts/api.md` 先定；只加端點，無破壞性變更 |
| III. 整合測試 | 通過 | migration 在真 PostgreSQL 上升級與降級；彙總在 PostgreSQL 驗證 |
| IV. 可觀測性 | 通過 | 角色變更寫稽核；回應不含他人資料 |
| V. YAGNI | 通過 | 不預留預算欄位；倍數用固定組成常數，不做可調設定 |

設計後重新檢查：結果相同，無偏離。

## Project Structure

### Documentation (this feature)

```text
specs/058-model-roles-cost-view/
├── spec.md  plan.md  research.md  data-model.md  quickstart.md  tasks.md
├── checklists/requirements.md
└── contracts/api.md
```

### Source Code (repository root)

```text
alembic/versions/0027_model_role.py
src/ai_api/
├── models/model_catalog.py          # role、is_install_default
├── services/model_roles.py          # 新：角色、倍數、預設挑選（唯一來源）
├── services/spending.py             # 新：個人花費摘要、當地日期界線
├── services/device_flow.py          # poll() 改用 model_roles 挑預設
└── api/{catalog,admin_model_access,admin_catalog,me}.py
frontend/src/
├── lib/model-roles.ts               # useModelRoles
├── components/model-role-badge.tsx  # 標示與說明文字
├── components/spending-card.tsx     # 儀表板花費卡
├── components/{member-overview,allocation-list}.tsx
└── routes/{catalog,catalog-detail,device-authorize}.tsx、admin/{model,model-detail}.tsx
tests/{unit,contract,integration}/
```

**Structure Decision**: 沿用既有前後端結構；規則集中在兩個新服務，頁面只顯示結果。

## Complexity Tracking

無需說明的違反。
