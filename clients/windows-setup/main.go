// Codex helper: sets Codex up for this platform, switches between it and the
// person's own account, and shows how much has been used.
// Specs: specs/067-windows-setup-helper, specs/068-codex-helper. Standard library only.
package main

import (
	"os"
	"path/filepath"
)

// Set when building: -ldflags "-X main.platform=https://..."
var platform string

func main() {
	home := os.Getenv("CODEX_HOME")
	if home == "" {
		user, err := os.UserHomeDir()
		if err != nil {
			tell("找不到你的使用者資料夾，無法設定 Codex。")
			os.Exit(1)
		}
		home = filepath.Join(user, ".codex")
	}
	if platform == "" {
		tell("這個檔案不完整，請回平台重新下載。")
		os.Exit(1)
	}
	run(platform, home)
}
