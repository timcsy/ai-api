# 驗證

1. `pytest tests/unit/test_budget_math.py tests/integration/test_budget_gate.py tests/contract/test_admin_budget_api.py`
2. 本機示範：開啟開關 → 進階達額度被拒、主力可用 → 加額後可用 → 關閉後恢復。
3. 上線後開關維持關閉；確認 `enforce` 為 false、真實呼叫正常。
