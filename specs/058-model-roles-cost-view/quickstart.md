# Quickstart 驗證

1. `.venv/bin/python -m pytest -q tests/unit/test_model_roles.py tests/contract/test_model_roles_api.py tests/contract/test_me_spending.py tests/integration/test_model_role_migration.py` 全過。
2. `cd frontend && npx vitest run && npm run typecheck && npm run lint` 全過。
3. 未設定任何角色：目錄、分配、授權頁與現在相同；安裝預設模型規則不變。
4. 後台把一個模型設為主力並指定為新安裝預設：成員頁出現主力／進階與「約 N 倍」。
5. 授權頁：該模型已勾選；同時勾其他模型後授權，安裝程式取得的預設是該模型。
6. 儀表板：今天與本月花費等於同期間呼叫紀錄的加總；換另一位成員登入看不到前者的資料。
