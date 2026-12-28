# API Contracts（皆為新增，無破壞性變更）

## `GET /me/spending`（登入成員；沒有任何可指定他人的參數）

```json
{
  "today_usd": 0.42,
  "month_usd": 6.13,
  "month_start": "2026-12-01T00:00:00+08:00",
  "share_percent": 12,
  "has_unpriced": false,
  "models": [
    {"model": "azure/x", "display_name": "X", "cost_usd": 5.0, "percent": 82, "call_count": 40}
  ]
}
```

- `share_percent`：四捨五入的整數；大於 0 但不到 0.5% 時為 `0`（畫面顯示「不到 1%」）；全校或自己為 0 時為 `null`。
- `models` 依花費由高到低。
- 401 未登入。

## `GET /catalog/model-roles`（啟用中的成員）

```json
{
  "configured": true,
  "install_default": "azure/a",
  "models": {
    "azure/a": {"role": "everyday", "cost_multiple": 1.0},
    "azure/b": {"role": "advanced", "cost_multiple": 6.0}
  }
}
```

- 只含該成員可見的模型。`configured`：至少有一個啟用中的主力模型；為 false 時畫面不顯示角色。
- `cost_multiple` 可為 `null`。預設模型對該成員不可見時 `install_default` 為 `null`。

## `PATCH /admin/catalog/models/{slug}/role`（管理員）

請求：`{"role": "everyday" | "advanced" | null, "install_default": false}`

- 200：`{"slug", "role", "is_install_default"}`；寫稽核。
- 404 `not_found`；422 值不合法。
- 409 `default_requires_everyday`、`default_requires_active`、`default_not_codex_compatible`。

## `GET /admin/catalog/models`

每列多兩個欄位：`role`（可為 null）、`is_install_default`。

## 裝置授權輪詢（格式不變）

`model` 的挑選順序：授權範圍內的有效預設 → 範圍內其他有效主力（依 slug）→ 現行規則。
