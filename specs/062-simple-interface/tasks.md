# Tasks: 簡化介面與單一用量百分比

測試先行：每個故事先寫會失敗的測試。A–D 依序上線，每部分都能單獨退回。

## Phase 1: Setup
- [X] T001 確認線上 `advanced_allowance_usd` 是否已填值（唯讀），結果記入 specs/062-simple-interface/research.md，不寫金額

## Phase 2: Foundational（A 的資料）
- [ ] T002 migration alembic/versions/0032_monthly_quota.py 與 src/ai_api/models/budget.py（data-model.md：`BudgetDay.quota_usd`）；測試 tests/integration/test_budget_migration.py

## Phase 3: US1 一眼知道還能用多少（P1，部分 A）
目標：一條百分比，且與實際限制一致。獨立測試：固定額度與呼叫，百分比等於總花費 ÷ 額度。
- [ ] T003 [P] [US1] 失敗測試 tests/integration/test_budget_check.py：月初額度受預算限制、月內不降、跨月可降、管理員調低下月生效（data-model.md：`BudgetConfig.advanced_allowance_usd`）
- [ ] T004 [P] [US1] 失敗測試 tests/integration/test_budget_gate.py：主力用量計入、用完後主力可用、省用時其他模型暫停、達 100% 與被擋同時發生
- [ ] T005 [P] [US1] 失敗測試 tests/contract/test_me_spending.py：`quota` 各狀態、按百分比加額、不回傳占全體比例
- [ ] T006 [US1] src/ai_api/services/budget.py 計算並記錄每月額度
- [ ] T007 [US1] src/ai_api/services/budget_gate.py 單一的「已用、額度」函式，限制、首頁與加額共用
- [ ] T008 [US1] src/ai_api/services/spending.py、src/ai_api/api/me.py 回傳 `quota`
- [ ] T009 [US1] frontend/src/components/quota-bar.tsx（新）、member-overview.tsx、advanced-allowance.tsx 與測試 frontend/src/__tests__/quota-bar.test.tsx
- [ ] T010 [US1] frontend/src/routes/admin/budget.tsx 改為「每人每月額度」的說明與欄位
- [ ] T011 [US1] 全套測試、部署 A、比對前後帳目

## Phase 4: US2 知道選哪個模型划算（P1，部分 B）
目標：每天約幾元、占幾 %、能用幾天。獨立測試：固定 30 天紀錄，三個數字與手算一致。
- [ ] T012 [P] [US2] 失敗測試 tests/integration/test_habits.py：中位數、不足 3 天用全體、不足 5 人用內建、爆量日不影響
- [ ] T013 [P] [US2] 失敗測試 tests/contract/test_me_estimates.py
- [ ] T014 [US2] src/ai_api/services/habits.py（新）與 src/ai_api/api/me.py `GET /me/estimates`
- [ ] T015 [US2] frontend/src/routes/catalog.tsx、catalog-detail.tsx 顯示估算與台幣單價；src/ai_api/services/model_roles.py、frontend/src/components/model-role-badge.tsx 移除花費倍數
- [ ] T016 [US2] 全套測試、部署 B、以自己的帳號核對一個模型的手算結果

## Phase 5: US3 只要兩頁就能開始（P2，部分 C）
目標：選單三項、沒有「分配」。獨立測試：登入到取得安裝指令不經過其他頁。
- [ ] T017 [P] [US3] 失敗測試 frontend/src/__tests__/start-page.test.tsx、legacy-redirects.test.tsx、app-shell.test.tsx
- [ ] T018 [US3] frontend/src/routes/start.tsx（新）、dashboard.tsx、frontend/src/lib/legacy-redirects.tsx、App.tsx、app-shell.tsx
- [ ] T019 [US3] 使用者畫面與錯誤訊息改用中性用詞：frontend/src/components/、src/ai_api/services/budget_gate.py、notifier_email.py、src/ai_api/proxy/responses.py；加測試擋住內部用詞

## Phase 6: US4 管理員四個入口（P2，部分 C）
目標：所有功能都找得到。獨立測試：逐一核對每個管理網址都屬於某一組。
- [ ] T020 [P] [US4] 失敗測試 frontend/src/__tests__/admin-sections.test.tsx：每個管理路由恰好屬於一組
- [ ] T021 [US4] frontend/src/lib/admin-sections.ts（新）、app-shell.tsx、routes/admin/observability.tsx、routes/admin/home.tsx（待處理事項排最前）
- [ ] T022 [US4] 全套測試、部署 C、逐一打開舊網址，並在 320／768／1280 像素量測

## Phase 7: US5 台幣與美金即時切換（P2，部分 D）
目標：一鍵切換所有金額。獨立測試：切換後同頁金額匯率一致，重新整理後維持。
- [ ] T023 [P] [US5] 失敗測試 frontend/src/__tests__/money.test.tsx
- [ ] T024 [US5] frontend/src/lib/money.ts、components/money.tsx（新），套用到 routes/admin/、components/admin-*-charts.tsx、per-call-scatter.tsx；定價輸入維持美金
- [ ] T025 [US5] 全套測試、部署 D

## Phase 8: Polish
- [ ] T026 依 quickstart.md 完整驗證；更新 knowledge/vision.md 與進行中檔，教訓寫入 knowledge/experience.md

## 依賴
T002 → US1 → US2（用到額度）；US3、US4 同時改 app-shell.tsx，依序做；US5 獨立，放最後以免與改版衝突。
可平行：T003–T005、T012–T013。最小可用範圍：US1。
