# 契約：安裝 Codex

## 本機頁

`GET state` 增加 `codex`：

```json
{"installed": "26.1.2.3", "latest": "26.1.3.0", "behind": true,
 "pack": {"version": "26.1.3.0", "problem": ""}, "done": 123, "total": 456}
```

`installed` 空字串：沒有桌面版。`pack` 為 `null`：旁邊沒有安裝檔；`problem` 有字：不能用的原因。

新步驟：`downloading`（有 `done`／`total`）、`verifying`、`installing`。

| POST | 內容 | 用途 |
|---|---|---|
| `get-codex` | `{close}` | 安裝或更新；有可用的旁邊檔案就用它，否則下載 |
| `pack` | | 準備上課用安裝包 |
| `stop` | | 停止下載 |

## 指令

`<小幫手>.exe --install-codex [安裝檔]`：以系統管理員執行，不顯示視窗；省略時用同資料夾的安裝檔。

| 結束代碼 | 意思 |
|---|---|
| 0 | 已安裝，或已有一樣新的版本 |
| 2 | 找不到可用的安裝檔 |
| 3 | 沒有通過檢查 |
| 5 | 不是系統管理員 |
| 其他 | Windows 的錯誤代碼 |
