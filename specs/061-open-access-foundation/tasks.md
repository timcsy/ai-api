# Tasks: 開放模型直接可用，並為組織與額度打地基

## A. 存取與帳目
- [X] T001 migration alembic/versions/0030_open_access.py 與模型（data-model.md：`organizations.name`、`members.org_id`、`call_records.member_id`、`call_records.allowance_source`）；測試 tests/integration/test_open_access_migration.py
- [X] T002 [P] [US1] [US2] [US4] [US5] 失敗測試 tests/contract/test_open_access.py
- [X] T003 [US1] src/ai_api/services/access.py
- [X] T004 [US1] [US2] src/ai_api/proxy/preflight.py、models.py 改問 access.py；更新既有測試中「金鑰範圍」的預期
- [X] T005 [US3] src/ai_api/services/records.py 與 router／responses／engine／realtime 記錄金鑰；測試歸戶
- [X] T006 [US3] src/ai_api/services/key_upkeep.py 補寫舊列、cli/run_key_upkeep.py、Helm 排程
- [X] T007 模組邊界測試 tests/unit/test_module_boundaries.py
- [ ] T008 [US1] 前端移除領取：catalog.tsx、catalog-detail.tsx；安裝與建立金鑰不需先領取
- [ ] T009 全套測試、部署、前後帳目比對

## B. 登入與金鑰
- [ ] T010 [US6] migration alembic/versions/0031_key_lifetime.py（data-model.md：`credentials.kind`、`credentials.expires_at`、`credentials.disabled_at`）
- [ ] T011 [P] [US6] 失敗測試 tests/contract/test_key_lifetime.py
- [ ] T012 [US6] allocations.py 查驗、device_flow.py、me.py、admin 恢復
- [ ] T013 [US6] key_upkeep.py 停用規則與 `--dry-run`
- [ ] T014 [US6] 前端 device-authorize.tsx、app-credentials-card.tsx、管理員恢復
- [ ] T015 全套測試、部署、先列數量再啟用

依賴：T001 → T003 → T004 → T005；T010 之後才做 T012–T014。A 可單獨上線。
