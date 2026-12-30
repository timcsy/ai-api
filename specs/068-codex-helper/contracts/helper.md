# 契約：Codex 小幫手

## 平台 `GET /v1/device/status`（Bearer 裝置金鑰）

```json
{
  "name": "顯示名稱", "computer": "own", "expires_at": null,
  "percent": 35, "headline": "本月已用 35%", "detail": "1 月 1 日重新計算。…", "slowed": false,
  "models": [{"name": "模型", "percent": 80}],
  "notices": [{"id": "used-80-2026-12", "title": "…", "text": "…"}],
  "page": "https://平台/dashboard"
}
```

401：金鑰無效。403 `not_a_device`：不是裝置登入的金鑰。查詢不更新最後使用時間。

## 平台 `DELETE /v1/device`（Bearer 裝置金鑰）

這台電腦登出：只停用這把金鑰，回 204。401：金鑰無效。403 `not_a_device`。

## 本機頁

`GET state` → `{step, message, link, code, running, account, own_saved, usage, usage_at, usage_error, installed, autostart, newer}`；`account` 為 `platform`、`own`、`none`。`own_use` 為 `{percent, resets, back}` 或 `null`：自己帳號的用量，只在本機從 Codex 的紀錄讀取，不傳到平台。

| POST | 內容 | 用途 |
|---|---|---|
| `setup` | `{close}` | 登入並寫入乾淨設定 |
| `switch` | `{to, close}` | 切換帳號 |
| `login` | | 用預設瀏覽器開登入頁 |
| `codex` | | 開啟 Codex |
| `own` | | 還沒有帳號時，打開 Codex 讓人登入自己的 ChatGPT；`step` 為 `own_login` |
| `refresh` | | 立即更新用量 |
| `install` | | 捷徑 |
| `ask-uninstall` / `keep` | | 詢問是否解除安裝／不要 |
| `uninstall` | `{on}` | 解除安裝；`on` 為同時登出本平台。完成後 `step` 為 `removed`，程式五秒後結束 |
| `apps` | | 打開 Windows 的應用程式清單 |
| `autostart` | `{on}` | 開機待命 |

`close` 為 `false` 而 Codex 執行中：回 `close_codex`，不做任何事。
