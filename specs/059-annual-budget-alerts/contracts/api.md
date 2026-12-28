# API

皆需管理員（既有 `require_admin_token`）。

**GET /admin/budget** → `{config: Config|null, suggested: Config, overview: Overview|null, days: Day[]}`（days 最近 60 天）

**PUT /admin/budget**（Config）→ 同 GET；422 於驗證失敗；寫稽核 `budget_config_updated`

**POST /admin/budget/preview**（Config）→ `Overview`；不寫入任何資料

**DELETE /admin/budget** → 204；回到未設定（每日紀錄保留）；寫稽核

Config：`{total_amount, currency, twd_per_usd, start_date, end_date, month_weights[12], reserve_percent, borrow_percent, member_daily_alert_usd|null, member_alerts_enabled}`

Overview：`{phase: "not_started"|"active"|"ended", state|null, total_usd, spent_usd, reserve_usd, month_allotment_usd, month_spent_usd, month_forecast_usd|null, borrow_limit_usd, everyday_reserve_usd|null, would_affect, runs_out_on: "YYYY-MM"|null, enough_data, everyday_configured, unpriced_calls, alert_threshold_usd}`

**GET /me/spending** 增加 `alert: {reasons: string[], suggested_model: {slug, display_name, times_cheaper}|null} | null`（只有今天的）。
