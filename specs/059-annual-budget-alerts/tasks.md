# Tasks: 年度預算與提醒——影子模式

規則：每個 story 先寫測試、確認失敗，再實作。欄位限制見 data-model.md。

## Phase 1: 基礎

- [X] T001 新增 `BudgetConfig`、`BudgetDay`、`SpendingAlert`（data-model.md 的 `BudgetConfig.month_weights`、`BudgetConfig.reserve_percent`、`BudgetConfig.borrow_percent`、`SpendingAlert.reasons` 等限制）於 src/ai_api/models/budget.py，並從 src/ai_api/models/__init__.py 匯出
- [X] T002 migration 於 alembic/versions/0028_annual_budget.py；往返測試於 tests/integration/test_budget_migration.py
- [X] T003 稽核事件 `budget_config_updated`、`budget_state_changed` 於 src/ai_api/models/auth_audit.py，前端標籤於 frontend/src/lib/status-label.ts

## Phase 2: US1 年度預算（P1）

- [X] T004 [P] [US1] 純函式測試於 tests/unit/test_budget_math.py：額度、結轉、超用、非整月、預備金釋出、預測、可用到何時
- [X] T005 [P] [US1] API 測試於 tests/contract/test_admin_budget_api.py：未設定、預覽不寫入、儲存、驗證、稽核、權限
- [X] T006 [US1] 實作 src/ai_api/services/budget_math.py
- [X] T007 [US1] 實作 src/ai_api/services/budget.py 的設定讀寫、花費查詢、總覽
- [X] T008 [US1] 端點於 src/ai_api/api/admin_budget.py 並在 src/ai_api/main.py 註冊
- [X] T009 [P] [US1] 前端測試於 frontend/src/__tests__/admin-budget.test.tsx
- [X] T010 [US1] 頁面 frontend/src/routes/admin/budget.tsx 與觀測頁籤、路由

## Phase 3: US2 狀態與通知（P2）

- [X] T011 [P] [US2] 狀態推演與受影響人數測試於 tests/unit/test_budget_math.py
- [X] T012 [P] [US2] 排程測試於 tests/integration/test_budget_check.py：未設定、通知一次、每日紀錄、重跑
- [X] T013 [US2] 狀態、受影響人數於 src/ai_api/services/budget_math.py；每日紀錄與通知於 src/ai_api/services/budget.py
- [X] T014 [US2] 信件樣板於 src/ai_api/services/notifier_email.py、訂閱於 src/ai_api/services/notifier_hook.py
- [X] T015 [US2] src/ai_api/cli/run_budget_check.py 與 deploy/helm/ai-api/templates/cronjob-budget.yaml、values.yaml

## Phase 4: US3 個人提醒（P3）

- [X] T016 [P] [US3] 測試於 tests/integration/test_spending_alerts.py：門檻、三種原因、每天一封、寄信失敗、服務型排除、隱私、刪除成員
- [X] T017 [US3] 實作 src/ai_api/services/spending_alerts.py 與 notifier_email.py 的單一收件人寄送
- [X] T018 [US3] `/me/spending` 的 alert 於 src/ai_api/services/spending.py；刪除成員於 src/ai_api/services/members.py
- [X] T019 [P] [US3] 前端測試與提醒區塊於 frontend/src/components/spending-card.tsx

## Phase 5: 收尾

- [X] T020 全套測試、ruff、mypy、前端檢查；本機實看畫面（含 320px）
- [X] T021 合併、部署、依 quickstart.md 驗證
- [X] T022 更新 knowledge/vision.md 與進行中檔

依賴：Phase 1 → US1 → US2；US3 只依賴 Phase 1 與 T007。MVP：US1。
