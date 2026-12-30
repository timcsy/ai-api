# Tasks: 安裝與更新 Codex、上課用安裝包

- [X] T001 用真的安裝檔試出一般帳號能否立即啟用 in .github/workflows/
- [X] T002 [US2] 測試先行：讀套件身分、拒絕別的套件與處理器、找旁邊的檔案 in clients/windows-setup/codex_test.go
- [X] T003 [US1] 測試先行：下載進度、續傳、停止、失敗不影響原狀 in clients/windows-setup/codex_test.go
- [X] T004 [US1] [US2] 實作 in clients/windows-setup/codex.go
- [X] T005 [US1] 簽章、提權、安裝、啟用 in clients/windows-setup/install_windows.go
- [X] T006 [US3] 上課用安裝包與說明，含測試 in clients/windows-setup/codex.go
- [X] T007 [US4] 版本比較、落後 7 天通知，含測試 in clients/windows-setup/codex.go
- [X] T008 頁面與測試 in clients/windows-setup/page.html, frontend/src/__tests__/windows-setup-page.test.ts
- [X] T009 安裝卡片：移除鏡像連結、加老師說明 in frontend/src/components/codex-install-card.tsx
- [X] T010 真實套件的每週驗證 in .github/workflows/codex-package.yml
- [X] T012 單一安裝程式：點開自動安裝並登入；平台保存最新一份 in clients/windows-setup/onefile.go, src/ai_api/services/codex_package.py, deploy/helm/ai-api/templates/codex-package.yaml
- [X] T013 外掛清單：平台保存複本、小幫手補上，含真實 Codex 的每週驗證 in src/ai_api/services/codex_plugins.py, clients/windows-setup/plugins.go
- [X] T014 裝好後自動刪除安裝程式 in clients/windows-setup/onefile.go, os_windows.go
- [ ] T011 部署；維護者在教室試用
