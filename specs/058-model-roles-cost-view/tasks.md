# Tasks: 看得到、選得對

**Input**: `specs/058-model-roles-cost-view/` 的 plan.md、spec.md、research.md、data-model.md、contracts/api.md

**Tests**: 憲法原則 I 要求先寫失敗測試，故每個故事都含測試任務。

## Phase 1: Setup

- [X] T001 確認基準：FastAPI／starlette 升版後的全套測試、ruff、mypy 全綠再開始（pyproject.toml、uv.lock）

## Phase 2: Foundational

無跨故事的前置工作；US1 不需要新欄位。

## Phase 3: User Story 1 - 看得到自己的花費 (P1)

**Goal**: 儀表板顯示今天、本月、各模型花費與占全校比例。

**Independent Test**: 只做這一階段即可上線；建立用量後登入比對數字。

- [X] T002 [P] [US1] 失敗測試：花費摘要契約（加總一致、排序、占比、不到 1%、零用量、未定價、隔離他人、當地日期界線、未登入 401）於 tests/contract/test_me_spending.py
- [X] T003 [P] [US1] 失敗測試：花費卡顯示、零用量、低估標示、載入失敗不影響儀表板於 frontend/src/__tests__/spending-card.test.tsx
- [X] T004 [US1] 實作當地日期界線與摘要彙總於 src/ai_api/services/spending.py
- [X] T005 [US1] 新增 `GET /me/spending` 於 src/ai_api/api/me.py
- [X] T006 [US1] 實作花費卡於 frontend/src/components/spending-card.tsx，並放進 frontend/src/components/member-overview.tsx 最上方

## Phase 4: User Story 2 - 選模型時知道差別 (P2)

**Goal**: 後台設定角色與預設；成員端顯示角色、倍數與說明。

**Independent Test**: 設定前成員頁不變；設定後三個頁面都出現標示。

- [X] T007 [P] [US2] 失敗測試：倍數計算、未分類視為進階、有效預設判斷於 tests/unit/test_model_roles.py
- [X] T008 [P] [US2] 失敗測試：角色設定、預設互斥與拒絕條件、稽核、成員只看得到可見模型於 tests/contract/test_model_roles_api.py
- [X] T009 [P] [US2] 失敗測試：migration 在 PostgreSQL 升級與降級、既有資料保留於 tests/integration/test_model_role_migration.py
- [X] T010 [P] [US2] 失敗測試：未設定時不顯示、設定後顯示角色與倍數、說明文字於 frontend/src/__tests__/model-role-badge.test.tsx
- [X] T011 [US2] 新增欄位於 src/ai_api/models/model_catalog.py 與 alembic/versions/0027_model_role.py，依 data-model.md 的 `model_catalog.role` 與 `model_catalog.is_install_default`
- [X] T012 [US2] 實作角色、倍數、有效預設、設定角色於 src/ai_api/services/model_roles.py，條件依 data-model.md 的 `model_catalog.role` 與 `model_catalog.is_install_default`
- [X] T013 [US2] 新增 `PATCH …/role` 於 src/ai_api/api/admin_model_access.py、`GET /catalog/model-roles` 於 src/ai_api/api/catalog.py，並在 src/ai_api/api/admin_catalog.py 的列表輸出兩個欄位
- [X] T014 [US2] 實作 frontend/src/lib/model-roles.ts 與 frontend/src/components/model-role-badge.tsx
- [X] T015 [US2] 在 frontend/src/routes/catalog.tsx、frontend/src/routes/catalog-detail.tsx、frontend/src/components/allocation-list.tsx 顯示標示
- [X] T016 [US2] 後台角色設定卡於 frontend/src/routes/admin/model-detail.tsx，列表標示於 frontend/src/routes/admin/model.tsx

## Phase 5: User Story 3 - 新安裝預設主力 (P3)

**Goal**: 安裝後 Codex 一開始就用預設主力。

**Independent Test**: 以不同勾選順序完成授權，取得的預設模型一致。

- [X] T017 [P] [US3] 失敗測試：挑選順序與勾選順序無關、只選進階、未設定時不變於 tests/contract/test_device_default_model.py
- [X] T018 [P] [US3] 失敗測試：授權頁預先勾選且可取消、顯示角色於 frontend/src/__tests__/device-authorize.test.tsx
- [X] T019 [US3] 於 src/ai_api/services/device_flow.py 的 `poll()` 改用 model_roles 挑選預設
- [X] T020 [US3] 於 frontend/src/routes/device-authorize.tsx 預先勾選並顯示標示

## Phase 6: Polish

- [X] T021 全套後端測試、ruff、mypy、前端 vitest、tsc、eslint 全綠
- [X] T022 部署到 ccsh 並依 quickstart.md 驗證：migration、新端點、未設定角色時行為不變
- [X] T023 更新 knowledge/vision.md 階段 45 的第一步狀態與 knowledge/draft/2026-12-28-自動迭代進行中.md

## Dependencies

- T001 → 全部。US1 獨立。US2 獨立。US3 依賴 US2 的 T011–T014。
- 同一故事內：測試 → 實作；T011 → T012 → T013；T014 → T015、T016。

## Parallel Example

- 開始時可同時寫 T002、T003、T007、T008、T009、T010。

## Implementation Strategy

- MVP＝US1。三個故事都完成後一次部署；US2 未設定前對成員沒有可見變化，可安全先上線。
