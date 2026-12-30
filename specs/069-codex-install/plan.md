# Implementation Plan: 安裝與更新 Codex、上課用安裝包

**Branch**: `069-codex-install` | **Date**: 2026-12-30 | **Spec**: [spec.md](spec.md)

## Technical Context

只改 `clients/windows-setup`（Go 標準函式庫）與安裝卡片文字；後端、資料庫不動。

## Constitution Check

測試先行、契約優先、以真實套件做整合測試、簡潔：✅。

## Research

| 決定 | 理由 | 沒選的 |
|---|---|---|
| 來源為 `persistent.oaistatic.com/codex-app-prod/ChatGPT-{x64,arm64}.msix` 與 `ChatGPT-License.xml` | OpenAI「Deploy the Windows app」文件列出的離線安裝檔 | 社群鏡像（條款禁止）、解析 Store 內部介面 |
| 以簽章與套件身分確認，不用 SHA 清單 | 簽章涵蓋每個位元組，換版不必更新清單；清單若與檔案同源就沒有作用 | 平台公布 SHA（官方更新後就會擋掉正版） |
| 高權限端是同一支程式的 `--install-codex`，再呼叫 Windows 內建的 `dism.exe` | 不必開 PowerShell；廣播軟體可直接用同一行 | 高權限 PowerShell（防毒會當成惡意行為） |
| 先為整台電腦安裝，再替目前使用者啟用 | 官方方法；輸入管理員密碼的人可能不是使用者本人 | 只替目前使用者安裝 |
| 更新以 Codex 內建的為主，小幫手只提醒 | 官方預設會自己更新；靜默更新需要常駐的高權限程式 | 高權限排程 |
| 最新版本看 `windows-store-update.json` | Codex 自己的檢查用同一個檔 | 下載後才知道 |

## 風險

- 官方下載點或發行者改變：每週自動用真的安裝檔跑一次流程。
- 還原卡電腦每次開機都是舊版，Codex 會各自更新而用掉網路流量：說明請老師更新還原點。
