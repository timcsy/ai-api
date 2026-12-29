# Tasks: 多組織

**Input**: `specs/064-organizations/`（plan、spec、research、data-model、contracts、quickstart）

**Tests**: 憲章要求測試先行；每段先寫失敗測試。

## Phase 1: Setup

- [x] T001 記錄上線前「每人 × 能用的模型」：唯讀匯出到暫存區，不進版本庫

## Phase 2: Foundational

- [x] T002 失敗測試 tests/integration/test_org_scope.py：依欄位自動分類每張資料表、查詢、加總、更新、刪除、關聯都被過濾；未分類的資料表讀取即報錯；寫入其他組織被拒；SQLite 與 Postgres 各跑一次
- [x] T003 src/ai_api/org_scope.py；alembic/versions/0035_organizations.py；models/organization.py、member.py、group.py、auth_audit.py 依 data-model.md 的 `organizations.disabled_at`、`members.is_org_admin`、`members.org_disabled`、`join_rules.org_id`、`auth_audit_log.org_id`

## Phase 3: User Story 1 — 組織之間互相看不到（P1）

**Independent Test**: 以組織管理者走訪所有後台路徑，找不到另一個組織的資料。

- [x] T004 [US1] 失敗測試 tests/contract/test_org_isolation.py：走訪所有 `/admin` 路徑；開放清單逐條相符；不能改平台管理者、不能提權
- [x] T005 [US1] src/ai_api/api/deps.py 的集中開放清單與 `?org_id=`；main.py 每次請求重設範圍
- [x] T006 [US1] 失敗測試 tests/contract/test_admin_organizations.py；src/ai_api/services/organizations.py、api/admin_organizations.py：建立、改名、停用、管理者
- [x] T007 [US1] services/groups.py、join_rules.py、join_codes.py、members.py、auth/audit.py：同組織檢查、加入碼帳號的組織、名稱重複的回應、稽核歸屬
- [x] T008 [US1] 失敗測試 frontend/src/__tests__/organizations.test.tsx；routes/admin/organizations.tsx、organization-detail.tsx；選單依身分顯示

## Phase 4: User Story 2 — 只有一個組織時一切照舊（P1）

**Independent Test**: 上線前後逐人比對相同；畫面沒有組織欄位。

- [x] T009 [US2] 測試只有一個組織時沒有組織欄位與篩選；超過一個時平台管理者可篩選
- [x] T010 [US1] [US2] 全套測試、本機逐頁量測、部署 A、與 T001 比對

## Phase 5: User Story 3 — 預算上限（P1）

**Independent Test**: 一個組織用完，另一個不受影響。

- [x] T011 [US3] 失敗測試 tests/integration/test_org_budget.py：兩種用完後規則、未正式啟用仍有效、暫時帳號、同時呼叫、不影響其他組織、沒有上限時算式不變
- [x] T012 [US3] alembic/versions/0036_organization_limits.py 依 data-model.md 的 `organizations.limit_usd`、`organizations.when_used_up`、`organizations.member_quota_usd`；services/org_budget.py；budget_gate.py、budget.py
- [x] T013 [US3] api/admin_organizations.py 的上限與 `GET/PATCH /admin/organization`；`group-budget` 依組織回報；接近上限時通知
- [x] T014 [US3] 前端：組織預算、每月額度；全套測試、部署 B

## Phase 6: User Story 4 — 新帳號進入正確的組織（P2）

**Independent Test**: 第一次登入後的組織與預覽一致。

- [X] T015 [US4] 失敗測試 tests/integration/test_org_rules.py；alembic/versions/0037_org_rules.py 依 data-model.md 的 `org_rules.conditions`、`model_catalog.org_ids`；services/org_rules.py；建立帳號時套用
- [X] T016 [US4] 規則端點、建議清單與畫面

## Phase 7: User Story 5 — 換組織（P2）

**Independent Test**: 過去用量留在原組織。

- [X] T017 [US5] 失敗測試、services/organizations.py 的預覽與執行、成員頁的操作

## Phase 8: User Story 6 — 模型限定組織（P3）

**Independent Test**: 其他組織在目錄看不到，呼叫也被拒絕。

- [X] T018 [US6] 失敗測試、services/access.py、模型頁設定

## Phase 9: Polish

- [X] T019 全套測試、quickstart 全部驗證、部署 C
- [X] T020 更新 vision、history、進行中檔與教訓

## Dependencies

T002–T003 擋住全部。US1、US2 一起上線；US3 之後 US4–US6 互不相依。
