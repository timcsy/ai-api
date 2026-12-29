# 驗證

1. `cd clients/windows-setup && go test ./...`；`GOOS=windows go vet ./...`。
2. CI 的 `windows-setup` 工作在 Windows 上跑同一組測試，並以編譯好的程式對假平台走完登入、寫入與還原。
3. 部署後：`curl <平台>/install/windows` 的雜湊等於下載檔案的 SHA-256。
4. 維護者在 Windows 電腦：下載、點兩下、完成設定、開 Codex 對話、再還原。
