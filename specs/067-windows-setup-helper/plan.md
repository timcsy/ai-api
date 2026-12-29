# Implementation Plan: Windows 一鍵設定程式

**Branch**: `main`（依專案慣例不另開分支） | **Date**: 2026-12-29 | **Spec**: [spec.md](spec.md)

## Summary

一個 Go 單檔程式。點兩下後在本機開一個只給自己用的網頁，沿用現有的瀏覽器登入流程取得金鑰，**先驗證連線、再備份、最後寫入**。檔案在建置平台映像檔時一起編譯，由平台自己提供下載。

## Technical Context

**Language/Version**: Go（只用標準函式庫）、Python 3.11+（一個端點）、TypeScript strict（安裝卡片）

**Primary Dependencies**: 不新增 Python 或前端套件；Go 沒有第三方套件

**Storage**: 不新增表、不新增 migration

**Testing**: `go test`（Linux 與 `windows-latest`）、pytest、vitest

**Target Platform**: Windows 10 以上，amd64（arm64 Windows 可執行 amd64 程式）

**Constraints**: 不需管理員權限；沒有主控台視窗；失敗時不留下任何變動

## Constitution Check

- I 測試先行：每個失敗情境先寫測試。✅
- II 契約優先：新端點見 `contracts/`；登入流程沿用既有契約。✅
- III 整合測試：在真正的 Windows runner 執行編譯好的程式，對假平台跑完整流程。✅
- IV 可觀測性：沿用既有登入流程的稽核；程式本身不回傳使用資料。✅
- V 簡潔：不用視窗框架、不用第三方套件、不做自動更新。✅

## Research

| 決定 | 理由 | 沒選的 |
|---|---|---|
| Go，畫面用本機網頁 | 單檔、免安裝環境；中文排版與按鈕不必自己畫；登入本來就要用瀏覽器 | Tauri（要 WebView2 與大型工具鏈）、.NET（可能要另裝執行環境）、批次檔（仍會跳出黑色視窗） |
| 先驗證、再寫入 | 失敗時根本沒動過檔案，比寫了再復原可靠 | 照搬一行指令的順序（先寫設定才登入） |
| 本機頁面綁 127.0.0.1、隨機埠、隨機通行碼、檢查 Host 與 Origin | 其他網頁不能操作它，也擋住 DNS rebinding | 固定埠 |
| 頁面定時回報；沒回報就結束 | 使用者只會關掉分頁 | 系統匣圖示 |
| 還原時略過屬於本平台的備份 | 裝兩次之後，最新備份就是本平台的設定，還原會等於沒還原 | 只取最新一份 |
| 平台網址在建置時寫入 | 使用者不必輸入；之後簽章的檔案內容固定 | 從檔名判斷（瀏覽器會改檔名） |
| 隨後端映像檔一起編譯並提供 | 版本永遠一致，不需另一個發布步驟 | GitHub Releases（申請簽章時再加） |
| 只偵測並提醒 `codex.exe` | 桌面版與編輯器都用它；強制關閉可能遺失工作 | 自動關閉 |

## Project Structure

```text
clients/windows-setup/          # Go 程式：main、server（本機頁）、setup（流程與檔案）、page.html
deploy/docker/Dockerfile        # 新增編譯階段
src/ai_api/api/install.py       # 下載與資訊端點
frontend/src/components/codex-install-card.tsx
frontend/src/routes/device-authorize.tsx   # 「回到終端機」改成也適用本程式
.github/workflows/ci.yml        # Go 測試（Linux + Windows）
```

## 風險

- 未簽章時 SmartScreen 會警告，部分防毒可能誤判：卡片說明，並保留一行指令。
- Codex 桌面版的程式名稱可能改變而偵測不到：畫面一律先提醒關閉。
- 映像檔弱點掃描會檢查 Go 標準函式庫：編譯映像檔用浮動標籤，自動取得修正版。
