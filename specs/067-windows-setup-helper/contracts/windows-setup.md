# 契約：Windows 一鍵設定程式

## 平台端點（公開，不需登入）

- `GET /install/windows` → `{"available": true, "url": "/install/codex-setup.exe", "sha256": "<64 hex>", "size": 123, "version": 4, "full": null}`；沒有這個程式，或程式是為別的網址建置時：`{"available": false}`。
- `GET /install/codex-setup.exe` → 檔案下載；沒有時 404。

## 本機頁（只在 127.0.0.1，網址含隨機通行碼）

| 方法 | 路徑 | 用途 |
|---|---|---|
| GET | `/<通行碼>/` | 說明頁 |
| GET | `/<通行碼>/state` | `{step, message, link, code, running, can_restore}`；兼作「頁面還開著」的回報。不含金鑰 |
| POST | `/<通行碼>/start` | `{"force": bool}` 開始或重試 |
| POST | `/<通行碼>/restore` | `{"force": bool}` 還原 |

`step`：`ready`、`close_codex`、`waiting`（等登入確認）、`checking`、`done`、`failed`、`restored`。通行碼不符回 404；`Host` 或 `Origin` 不是本機頁回 403。

## 檔案

`%CODEX_HOME%` 或 `%USERPROFILE%\.codex` 下的 `config.toml`、`auth.json`；備份 `*.bak-<yyyyMMdd-HHmmss>`、還原前 `*.prerestore-<時間>`，與現有指令相同。
