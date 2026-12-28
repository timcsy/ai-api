# 驗證

1. `.venv/bin/python -m pytest -q tests/unit/test_budget_math.py tests/contract/test_admin_budget_api.py tests/integration/test_budget_check.py`
2. 本機開示範資料：打開「管理員 → 觀測 → 預算」，只填總額與起訖日，按預覽 → 有數字但重新整理後仍未設定；儲存 → 顯示狀態。
3. `python -m ai_api.cli.run_budget_check`：未設定時印 `not configured` 並正常結束；設定後連跑兩次，通知只有一次。
4. 上線後：未設定預算，確認排程正常結束、成員畫面無變化、真實模型呼叫正常。
