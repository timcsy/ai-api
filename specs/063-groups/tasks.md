# Tasks: 群組與暫時帳號

**Input**: `specs/063-groups/`（plan、spec、research、data-model、contracts、quickstart）

**Tests**: 憲章要求測試先行；每段先寫失敗測試。

## Phase 1: Setup

- [ ] T001 記錄轉換前「每人 × 能用的模型」：唯讀匯出到暫存區，不進版本庫

## Phase 2: Foundational（A、B、C 共用）

- [ ] T002 失敗測試 tests/integration/test_groups_migration.py：標籤、規則、模型規則轉換；執行兩次筆數不變；多於一條啟用規則時全部停用
- [ ] T003 src/ai_api/models/group.py：Group、GroupMember、JoinRule，限制依 data-model.md 的 `groups.name`、`groups.ends_at`、`groups.share_usd`、`groups.open_max_usd`、`join_rules.conditions`、`join_rules.group_ids`；alembic/versions/0033_groups.py；`model_catalog` 加兩欄
- [ ] T004 tests/unit/test_module_boundaries.py 登記新檔案，不新增例外

## Phase 3: User Story 1 — 用群組取代標籤（P1）

**Independent Test**: 轉換前後逐人比對能用的模型，完全相同。

- [ ] T005 [P] [US1] 失敗測試 tests/contract/test_admin_groups_api.py、tests/unit/test_model_access_groups.py
- [ ] T006 [US1] src/ai_api/services/groups.py：建立、加入、移出、影響計算；src/ai_api/services/model_access.py 改讀群組
- [ ] T007 [US1] src/ai_api/api/admin_groups.py；admin_model_access.py、admin_diagnose.py、admin_catalog.py、admin_members.py、usage.py、cli/load_models.py 改用群組；移除 admin_tags.py、services/member_tags.py
- [ ] T008 [P] [US1] 失敗測試 frontend/src/__tests__/admin-groups.test.tsx
- [ ] T009 [US1] frontend/src/routes/admin/groups.tsx、group-detail.tsx；成員、模型、用量頁改用群組；移除標籤頁；選單與舊網址轉址

## Phase 4: User Story 4 — 自動加入規則（P2，隨 A 上線）

**Independent Test**: 多種帳號登入後加入的群組與預覽一致。

- [ ] T010 [P] [US4] 失敗測試 tests/unit/test_join_rules.py、tests/integration/test_join_rules_login.py（含未驗證 email、手動移出、規則故障、暫時帳號略過）
- [ ] T011 [US4] src/ai_api/services/join_rules.py；auth/google_oidc.py 缺少驗證欄位視為未驗證；api/auth.py、services/members.py 套用；移除 services/tag_rules.py、api/admin_tag_rules.py
- [ ] T012 [US4] api/admin_groups.py 的規則端點；frontend/src/routes/admin/join-rules.tsx 與測試
- [ ] T013 [US1] [US4] 全套測試、本機逐頁量測、部署 A、與 T001 逐人比對

## Phase 5: User Story 3 — 一條百分比涵蓋所有額度（P1）

**Independent Test**: 多筆額度與一串用量，扣款順序與百分比和手算一致。

- [ ] T014 [P] [US3] 失敗測試 tests/unit/test_group_allowance.py、tests/integration/test_group_allowance.py（順序、共用上限、同時呼叫、未正式啟用仍有效、個人額度不受影響）
- [ ] T015 [US3] models/group.py 加 JoinCode；members 與 call_records 加欄；alembic/versions/0034_group_allowances.py，限制依 data-model.md 的 `join_codes.max_uses`、`join_codes.expires_at`、`join_codes.code_hash`
- [ ] T016 [US3] src/ai_api/services/group_allowance.py；budget_gate.py（R4、R5）、records.py（R3）、budget.py、habits.py
- [ ] T017 [US3] api/me.py 的 `quota.sources`；frontend/src/components/quota-bar.tsx、spending-card.tsx 與測試

## Phase 6: User Story 2 — 辦一場活動（P1）

**Independent Test**: 群組管理者全程不需平台管理者。

- [ ] T018 [P] [US2] 失敗測試 tests/contract/test_groups_api.py、test_join_api.py（權限逐一端點、代碼用完／到期／停用、嘗試鎖定、到期即失效、密碼重設範圍）
- [ ] T019 [US2] services/join_codes.py、api/join.py、api/groups.py；帳號可用判斷集中並用於 auth/sessions.py、api/deps.py、api/auth.py、proxy/auth.py、proxy/realtime.py
- [ ] T020 [US2] frontend/src/routes/join.tsx、groups.tsx、group.tsx；登入頁入口；群組詳情的期間、額度、管理者設定
- [ ] T021 [US2] [US3] 全套測試、外流模擬、本機兩個瀏覽器走完一場活動、部署 B

## Phase 7: User Story 5 — 用一般語言寫規則（P3）

**Independent Test**: 數段描述產出的規則，實際結果與預覽一致。

- [ ] T022 [P] [US5] 失敗測試 tests/unit/test_rule_writer.py（格式驗證、歧義、模型不可用、名冊外帳號被丟棄、不送成員資料）
- [ ] T023 [US5] src/ai_api/services/rule_writer.py、兩個端點、frontend/src/routes/admin/join-rules.tsx 的描述欄
- [ ] T024 [US5] 以真實模型驗證 6 段描述；全套測試、部署 C

## Phase 8: Polish

- [ ] T025 依 quickstart.md 完整驗證；更新 knowledge/vision.md、進行中檔；決策轉變寫 history，教訓寫 experience

## Dependencies

- T001–T004 → A（US1、US4）→ B（US3 先於 US2：代碼要有損失上限才能開放）→ C → T025。
- [P] 可同時進行：各段的失敗測試；後端完成契約後，前後端可並行。

## Implementation Strategy

先交付 A（取代標籤、結果不變），再交付 B（可辦活動），最後 C。若第一場活動很近，A 的前端可先只做列表與詳情，盡快進入 B。
