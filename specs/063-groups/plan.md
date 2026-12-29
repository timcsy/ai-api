# Implementation Plan: 群組與暫時帳號

**Branch**: `063-groups`（直接在 main 上分段提交） | **Date**: 2026-12-29 | **Spec**: [spec.md](./spec.md)

## Summary

以群組取代標籤，並在群組上加期間、額度、管理者與加入碼。呼叫前依序檢查群組額度、暫時帳號、個人額度；寫入呼叫紀錄時決定扣哪一筆。三次上線，每次可單獨退回：

- **A 群組與自動加入規則**（US1、US4）：取代標籤頁與標籤規則頁。
- **B 額度、加入碼、暫時帳號**（US2、US3）。
- **C 一般語言寫規則**（US5）。

US4 提前到 A，因為移除標籤頁時標籤規則必須同時有去處。

## Technical Context

**Language/Version**: Python 3.11+；TypeScript strict、React 19、Vite 6

**Primary Dependencies**: FastAPI、SQLAlchemy 2.x async、Alembic、Pydantic v2、litellm（C）；TanStack Query、shadcn/ui。不新增套件。

**Storage**: PostgreSQL（正式）、SQLite（測試）；migration `0033`（A）、`0034`（B），只新增

**Testing**: pytest（契約、整合、單元）、vitest；本機展示環境逐頁量測

**Target Platform**: 既有叢集

**Project Type**: web application

**Performance Goals**: 沒有群組額度的人，每次呼叫只多一次有索引的查詢；有群組額度的人最多三次

**Constraints**: 到期後 1 分鐘內失效；上一版程式在新資料表結構下仍能運作

**Scale/Scope**: 約百位成員；單場活動預期數十人，加入碼上限 1000

## Constitution Check

| 原則 | 結果 |
|---|---|
| I 測試先行 | 通過：每段先寫失敗測試；修正 `email_verified` 也先有重現測試 |
| II 契約優先 | 通過：見 contracts/api.md。移除 `/admin/tags*` 是破壞性變更，只有自家前端使用；上線期間舊分頁的請求會得到 404 |
| III 整合測試 | 通過：轉換以真實 migration 測試；上線後真實模型驗證 |
| IV 可觀測性 | 通過：成員關係、規則、代碼、額度變更都寫稽核；代碼與密碼不寫入 |
| V 簡潔 | 通過：不做巢狀、不做預先保留、不做標籤同步、不做額度的通用抽象（只有個人與群組兩種） |

設計後重查：結果不變。

## Project Structure

```text
src/ai_api/
├── models/group.py                 # Group、GroupMember、JoinRule；B 加 JoinCode
├── services/groups.py              # 成員關係的唯一入口、影響計算
├── services/join_rules.py          # 比對、預覽、登入時套用（取代 tag_rules.py）
├── services/join_codes.py          # B
├── services/group_allowance.py     # B：剩餘額度、扣哪一筆、合計百分比
├── services/rule_writer.py         # C
├── services/model_access.py        # 改讀群組
├── services/budget_gate.py         # B：R4 的檢查順序
├── api/admin_groups.py             # 取代 admin_tags.py、admin_tag_rules.py
├── api/groups.py、api/join.py       # B
└── auth/                           # 登入成功後套用規則；帳號可用判斷集中一處
alembic/versions/0033_groups.py、0034_group_allowances.py
frontend/src/
├── routes/admin/groups.tsx、group-detail.tsx、join-rules.tsx
├── routes/groups.tsx、group.tsx、join.tsx    # B
└── lib/admin-sections.ts、legacy-redirects.tsx  # /admin/tag → /admin/group
```

**Structure Decision**: 群組與規則屬於 organization 模組；額度計算屬於 allowance 模組，只透過 `groups.py` 取得成員關係。模組邊界測試不新增例外。

## Complexity Tracking

無。
