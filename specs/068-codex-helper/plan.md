# Implementation Plan: Codex 小幫手（Windows）

**Branch**: `068-codex-helper`（用 PR 先在 Windows CI 上驗證） | **Date**: 2026-12-30 | **Spec**: [spec.md](spec.md)

## Summary

擴充 `clients/windows-setup`：同一個檔案、同一個下載位置。加上右下角圖示與通知、帳號切換、用量、捷徑。平台新增一個用裝置金鑰查詢的端點。

## Technical Context

Go 標準函式庫（Windows API 直接呼叫，不加第三方套件）；後端與前端不加套件；不加表、不加 migration。

## Constitution Check

測試先行、契約優先、Windows CI 整合測試、簡潔：✅。

## Research

| 決定 | 理由 | 沒選的 |
|---|---|---|
| 沿用本機網頁，用 Edge 的應用程式模式開成獨立視窗 | 看起來就是一個程式；Windows 10 以上都有 Edge；現有頁面與測試照用 | WebView2、Tauri（體積與工具鏈） |
| 登入頁另用預設瀏覽器開 | 使用者平常登入平台的地方，通常已經登入 | 在 Edge 視窗裡登入 |
| 兩份帳號設定各存一格，離開時保存 | ChatGPT 的登入資訊會更新，還原舊備份會變成失效的登入 | 每次還原備份 |
| 以套件識別 `OpenAI.Codex_` 與 `codex.exe` 找 Codex | 桌面版可能顯示為 ChatGPT；官方原始碼說識別不變 | 只看檔名 |
| 先請視窗關閉，幾秒後才強制結束 | 讓 Codex 有機會存檔；常駐程式通常不會因關視窗而結束 | 直接強制結束 |
| 通知文字由平台產生 | 之後改規則不必請大家更新程式 | 寫在程式裡 |
| 捷徑用系統的 ShellLink 介面；開機待命是「啟動」資料夾的捷徑 | 使用者看得到、刪得掉 | 登錄檔、排程 |
| 執行中的程式用視窗類別名稱找到 | 不需鎖定檔；第二次點開只是叫出視窗 | 固定埠 |

## Structure

```text
clients/windows-setup/  accounts.go（兩份設定、切換）、setup.go（登入）、usage.go（用量與通知）、server.go、page.html
                        os_windows.go、tray_windows.go、shortcut_windows.go、os_other.go、icon.ico
src/ai_api/services/device_status.py、src/ai_api/proxy/device_status.py
```

## 風險

- 編輯器裡的 Codex 也會被關閉：按鈕旁說明。
- 防毒可能更在意會常駐的未簽章程式：不寫登錄檔、不提權；簽章仍是最終解法。
