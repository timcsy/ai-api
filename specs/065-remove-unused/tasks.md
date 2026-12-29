# Tasks: 清理沒有作用的功能

## Phase 1: Tests（先失敗）

- [X] T001 [US1] tests/contract/test_removed_routes.py：移除的端點不存在，保留的端點還在
- [X] T002 [P] [US2] tests/contract/test_open_access.py：撤回後即使沒有鎖定紀錄仍被擋，重新授權後恢復
- [X] T003 [P] [US1] frontend/src/__tests__/legacy-redirects.test.tsx：舊網址轉到預算頁

## Phase 2: US1 後台只剩有作用的設定

- [X] T004 [US1] 移除配額池：src/ai_api/api/quota_pool.py、services/quota_pool.py、cli/run_rebalance.py、deploy/helm/ai-api/templates/cronjob-rebalance.yaml、values.yaml
- [X] T005 [US1] 移除來源限制：src/ai_api/auth/policy.py、api/auth.py、api/join.py、api/admin_access.py、services/access_control.py
- [X] T006 [US1] 前端移除對應頁面、選單、開關與轉址

## Phase 3: US2 使用者感覺不到

- [X] T007 [US2] 移除領取：src/ai_api/services/self_service.py、api/me.py、api/admin_self_service.py 的鎖定端點；services/access.py 簡化撤回判斷

## Phase 4: Polish

- [ ] T008 全套測試、quickstart、部署
- [ ] T009 更新 knowledge 的 vision、history、進行中檔

## Dependencies

T001–T003 → T004–T007 → T008 → T009。
