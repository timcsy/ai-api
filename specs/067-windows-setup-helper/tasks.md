# Tasks: Windows 一鍵設定程式

**Input**: [plan.md](plan.md)、[spec.md](spec.md)、[contracts/windows-setup.md](contracts/windows-setup.md)

## Phase 1: 共用

- [X] T001 建立 Go 模組與平台網址的建置參數 in clients/windows-setup/go.mod, clients/windows-setup/main.go

## Phase 2: User Story 1、2（P1）設定與失敗保護

- [X] T002 [US1] 測試先行：設定內容與 codex.ps1.tmpl 相同、既有設定先備份、金鑰不出現在狀態中 in clients/windows-setup/setup_test.go
- [X] T003 [US2] 測試先行：拒絕、過期、驗證不過、寫到一半失敗時檔案不變；重試不需再登入 in clients/windows-setup/setup_test.go
- [X] T004 [US1] 登入、驗證、備份、寫入、復原 in clients/windows-setup/setup.go
- [X] T005 [US1] 本機頁與防護（通行碼、Host、Origin、閒置結束），含測試 in clients/windows-setup/server.go, clients/windows-setup/server_test.go, clients/windows-setup/page.html
- [X] T006 [US1] 偵測執行中的 Codex、開啟瀏覽器 in clients/windows-setup/os_windows.go, clients/windows-setup/os_other.go

## Phase 3: User Story 3（P2）還原

- [X] T007 [US3] 測試先行：裝兩次仍還原到最初設定；沒有備份時不變動；互通一行指令的備份 in clients/windows-setup/setup_test.go, clients/windows-setup/setup.go

## Phase 4: User Story 4（P2）下載

- [X] T008 [US4] 測試先行後實作兩個端點 in tests/contract/test_install_endpoint.py, src/ai_api/api/install.py
- [X] T009 [US4] 安裝卡片：Windows 顯示下載、雜湊、未簽章說明；一行指令保留 in frontend/src/components/codex-install-card.tsx
- [X] T010 [US4] 授權頁文字不再只提終端機 in frontend/src/routes/device-authorize.tsx

## Phase 5: 建置與收尾

- [X] T011 映像檔編譯階段 in deploy/docker/Dockerfile
- [X] T012 CI：Linux 與 Windows 的 Go 測試、Windows 上執行編譯好的程式 in .github/workflows/ci.yml
- [X] T013 部署、核對雜湊；維護者真機試用；更新 knowledge/

T002、T003 先於 T004；T008 與 Phase 2 互不相依。
