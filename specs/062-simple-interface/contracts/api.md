# Contracts

## GET /me/spending（擴充）
新增 `quota`；移除 `share_percent` 與 `allowance`。
```json
{"quota": {
  "status": "not_started | counting | saving | exhausted",
  "percent": 38,
  "enforced": false,
  "resets_on": "2027-02-01",
  "starts_on": null,
  "topup": {"max_percent": 100, "left": 2}
}, "twd_per_usd": 32.5}
```
- `not_started`：`percent` 為 null，`starts_on` 有值或為 null（未設定預算）。
- `topup` 為 null：未正式啟用、省用或已用完次數。
- 不回傳額度金額：使用者看的是百分比；`month_usd` 仍提供給詳細用量。

## POST /me/budget/topups（既有）
請求改為 `{"percent": 25, "purpose": "..."}`；仍接受舊的 `amount_usd`。回傳新的 `quota`。

## GET /me/estimates（新）
```json
{"basis": "own | typical", "twd_per_usd": 32.5,
 "models": {"azure/x": {"daily_usd": 0.12, "percent_per_day": 2.0, "days_left": 50, "enough_for_month": false}}}
```
- 只列產生文字、按 token 計價且有定價的模型；其他模型前端用目錄既有的單價。
- 額度未知時 `percent_per_day`、`days_left` 為 null。
- 匯率未設定時 `twd_per_usd` 為 null，前端顯示美金。

## GET /catalog/model-roles
移除 `cost_multiple`，保留 `role` 與 `install_default`。

## 錯誤
額度用完沿用既有錯誤碼 `budget_limited`；訊息改為「你本月的額度已用完」，不提「進階額度」與已移除的頁面。

## GET /me/exchange-rate（新）
`{"twd_per_usd": 32.5}`；未設定時為 null，此時後台只顯示美金並指向匯率設定。任何登入者可讀，全站金額換算共用這一個來源。
