# Tasks: Codex 小幫手（Windows）

- [ ] T001 [US3] 測試先行：端點只收裝置金鑰、不更新最後使用時間、數字與個人頁一致 in tests/contract/test_device_status.py
- [ ] T002 [US3] [US4] 用量摘要與通知規則 in src/ai_api/services/device_status.py, src/ai_api/proxy/device_status.py
- [ ] T003 [US1] 測試先行：來回切換、更新過的登入、失效後重新登入、沒有自己的帳號、失敗復原、與一行指令的備份互通 in clients/windows-setup/accounts_test.go
- [ ] T004 [US1] 兩份帳號設定與切換 in clients/windows-setup/accounts.go, clients/windows-setup/setup.go
- [ ] T005 [US2] 找出並關閉 Codex，含 Windows 測試 in clients/windows-setup/os_windows.go, clients/windows-setup/os_windows_test.go
- [ ] T006 [US3] [US4] 定時更新用量、每件事只通知一次，含測試 in clients/windows-setup/usage.go, clients/windows-setup/usage_test.go
- [ ] T007 [US4] 右下角圖示、選單、通知、單一執行個體 in clients/windows-setup/tray_windows.go
- [ ] T008 [US5] 安裝、捷徑、開機待命、移除、新版提示，含 Windows 測試 in clients/windows-setup/shortcut_windows.go
- [ ] T009 頁面與測試 in clients/windows-setup/page.html, frontend/src/__tests__/windows-setup-page.test.ts
- [ ] T010 安裝卡片文字 in frontend/src/components/codex-install-card.tsx
- [ ] T011 CI：Windows 上執行、截圖檢查、部署、維護者試用
