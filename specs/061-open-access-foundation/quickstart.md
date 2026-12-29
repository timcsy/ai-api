# 驗證

1. `pytest tests/unit tests/contract`、`pytest tests/integration` 全綠。
2. 真 Postgres：`alembic upgrade head` → 以舊版程式寫入一筆呼叫 → 新版補寫後對得到人。
3. 上線前後各跑一次同期間「人 × 模型」的次數、用量、花費彙總，逐列相同。
4. 用只含一個模型的測試金鑰呼叫另一個開放模型：200；停用帳號後 401。
5. `run_key_upkeep --dry-run` 列出將停用的數量，確認後才啟用排程。
