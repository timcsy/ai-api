# Plan: 071 後台重新設計

**Stack**：既有 FastAPI / SQLAlchemy async / React 19，不新增套件。migration `0041` 只加 `budget_topups.by_admin`。

## 後端
- `services/usage.py`：`spent_by_person(since)` 一次查出每人每模型的個人、群組、固定服務花費與最後使用；`blocked_people(since)`。
- `services/budget_gate.py`：`month_quotas()` 一次算出每人額度（與 `_decide` 同來源）；`grant()`、`take_back()`。
- `services/allocations.py`：`exceptions()` 只回被暫停與固定服務用的。
- `services/admin_overview.py`：組合成 `GET /admin/overview` 與 `GET /admin/members/money`。
- `services/suppliers.py`：`publish()` 從供應商模型建立對外模型，與切換共用實際呼叫測試。

## 前端
- `routes/admin/home.tsx` 重寫；`members.tsx` 換欄位；`member-detail.tsx` 以額度開頭；`model.tsx` 合併 `catalog-manage` 與 `model-sources`；`usage.tsx` 依花費排序。
- 移除 `routes/admin/allocations.tsx`、`catalog-manage.tsx`，舊網址轉址。

## 風險
- 舊的 token 配額在「正式啟用」關閉時仍會擋人（近 7 天擋了 102 次）。關閉開關旁說明這件事；欄位的移除等一月確認後再做。
