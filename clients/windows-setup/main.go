// Sets up Codex for this platform: double-click, sign in once in the browser, done.
// Spec: specs/067-windows-setup-helper. Standard library only.
package main

import (
	"os"
	"path/filepath"
	"time"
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
	// Browsers slow a hidden tab down to about one request a minute.
	if err := serve(NewSetup(platform, home), openBrowser, 3*time.Minute); err != nil {
		tell("無法開啟設定頁：" + err.Error())
		os.Exit(1)
	}
}
