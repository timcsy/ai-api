# Tasks: 自動調節

- [X] T001 模型欄位與 `BudgetTopup`（data-model.md：`budget_config.topup_max_count`、`budget_config.topup_pool_percent`、`budget_topups.purpose`）於 src/ai_api/models/budget.py；migration alembic/versions/0029_budget_enforcement.py；往返測試 tests/integration/test_budget_migration.py
- [X] T002 [P] [US1] 測試：tests/unit/test_budget_math.py（額度水位）、tests/integration/test_budget_gate.py（各狀態、主力不中斷、服務型、未定價、每日上限、年度用完、過期資料、讀取失敗、關閉）
- [X] T003 [US1] src/ai_api/services/budget_math.py、budget.py：進階額度與受影響人數
- [X] T004 [US1] src/ai_api/services/budget_gate.py 與 src/ai_api/proxy/preflight.py、router.py 的紀錄對應
- [X] T005 [P] [US2] 測試：加額（即時生效、各上限、跨月、省用、刪除成員、隱私）
- [X] T006 [US2] 加額服務與端點 src/ai_api/api/me.py、admin_budget.py
- [X] T007 [P] [US3] 前端測試 frontend/src/__tests__/advanced-allowance.test.tsx、admin-budget.test.tsx
- [X] T008 [US3] frontend/src/components/advanced-allowance.tsx、frontend/src/routes/admin/budget.tsx
- [ ] T009 全套測試、實看畫面、部署（開關關閉）、更新 vision 與進行中檔
