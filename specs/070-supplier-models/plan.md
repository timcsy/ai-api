# Implementation Plan: 供應商模型與切換

**Constitution Check**: 測試先行 ✓；單一真相 ✓（價格＝公開價 × 供應商倍率，來源只由 `suppliers.set_source` 寫）；不新增套件 ✓；資料庫只加不改 ✓。

## 資料（migration 0040，只加）
- `suppliers`：name、amount、currency、start_date、end_date、enabled、points_per_usd、twd_per_point。
- `supplier_models`：credential_id、upstream_model（含 provider 前綴），唯一。
- `provider_credentials.supplier_id`、`model_catalog.supplier_model_id`、`model_catalog.price_changed_at`、`call_records.supplier_id`。
- 搬移：對外模型最多的那種供應商類型成為一個供應商，承接年度總額與起訖日；其他金鑰各成一個、未啟用。已指定金鑰的模型各得一筆 `supplier_models`。

## 決定
- **價格**：`price_list` 仍是（provider, 模型）的公開美元價。點數供應商＝公開價 × 每美元點數 × 每點台幣 ÷ 匯率。放棄「每家每模型各填價格」：現在用不到，要填的欄位多又容易漏。
- **計費入口**：preflight 回傳 `billing`（provider、模型、倍率、供應商），各端點都用它查價並記錄，不各自拼。
- **年度總額**：供應商變動時寫回 `budget_config.total_amount`，其他預算程式不必改；一個函式負責寫。
- `provider_credential_id` 由 `set_source` 同步寫入，讓前一版程式還能回復。

## 介面
- `GET/POST /admin/suppliers`、`PATCH/DELETE /admin/suppliers/{id}`
- `POST /admin/supplier-models`、`DELETE /admin/supplier-models/{id}`
- `GET /admin/model-sources`、`PUT /admin/model-sources`
- 前端：供應商頁加供應商卡片；新頁「切換供應商」；預算頁總額改唯讀。
