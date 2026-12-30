package main

import (
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"slices"
	"testing"
	"time"
	"unsafe"
)

func TestMain(m *testing.M) {
	if os.Getenv("PRETEND_TO_BE_CODEX") != "" {
		time.Sleep(30 * time.Second)
		return
	}
	os.Exit(m.Run())
}

func pretend(t *testing.T, path string) *exec.Cmd {
	t.Helper()
	self, err := os.ReadFile(os.Args[0])
	if err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(filepath.Dir(path), 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, self, 0o700); err != nil {
		t.Fatal(err)
	}
	cmd := exec.Command(path)
	cmd.Env = append(os.Environ(), "PRETEND_TO_BE_CODEX=1")
	if err := cmd.Start(); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = cmd.Process.Kill(); _ = cmd.Wait() })
	return cmd
}

func TestClosesAllOfCodexAndNothingElse(t *testing.T) {
	d := &windowsDesktop{}
	if d.CodexRunning() {
		t.Skip("a real Codex is running here")
	}
	dir := t.TempDir()
	other := pretend(t, filepath.Join(dir, "codex-notes.exe"))
	if d.CodexRunning() {
		t.Fatal("mistook another program for Codex")
	}
	pretend(t, filepath.Join(dir, "Codex.exe"))
	if !d.CodexRunning() {
		t.Fatal("an editor's codex.exe not seen")
	}
	if app, err := d.CloseCodex(); app || err != nil {
		t.Fatalf("%v %v", app, err)
	}
	// The app may be called ChatGPT; its package is still OpenAI.Codex.
	pretend(t, filepath.Join(dir, "OpenAI.Codex_26.1.0.0_x64__abc123", "app", "ChatGPT.exe"))
	if app, err := d.CloseCodex(); !app || err != nil {
		t.Fatalf("%v %v", app, err)
	}
	if d.CodexRunning() || d.app != "OpenAI.Codex_abc123!App" {
		t.Errorf("%q", d.app)
	}
	if !slices.ContainsFunc(tasks(t), func(id int) bool { return id == other.Process.Pid }) {
		t.Error("closed a program that is not Codex")
	}
}

func tasks(t *testing.T) []int {
	t.Helper()
	out, err := exec.Command("powershell", "-NoProfile", "-Command", "ConvertTo-Json @(Get-Process | % Id)").Output()
	if err != nil {
		t.Fatal(err)
	}
	var ids []int
	if err := json.Unmarshal(out, &ids); err != nil {
		t.Fatal(err)
	}
	return ids
}

func TestShortcutOpensTheProgram(t *testing.T) {
	path := filepath.Join(t.TempDir(), "helper.lnk") // the reader below cannot open other names
	target := os.Args[0]
	if err := makeShortcut(path, target, trayOnly); err != nil {
		t.Fatal(err)
	}
	cmd := exec.Command("powershell", "-NoProfile", "-Command",
		"$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:LNK); ConvertTo-Json @($s.TargetPath, $s.Arguments)")
	cmd.Env = append(os.Environ(), "LNK="+path)
	out, err := cmd.Output()
	var got []string
	if err == nil {
		err = json.Unmarshal(out, &got)
	}
	if err != nil || len(got) != 2 || filepath.Base(got[0]) != filepath.Base(target) || got[1] != trayOnly {
		t.Errorf("%q %v", got, err)
	}
}

func TestInstallsForThisPersonAndGoesAwayAgain(t *testing.T) {
	if os.Getenv("CI") == "" {
		t.Skip("puts shortcuts on the desktop")
	}
	d := &windowsDesktop{}
	if err := d.Install(); err != nil || !d.Installed() || d.Autostart() {
		t.Fatal(err)
	}
	if err := d.SetAutostart(true); err != nil || !d.Autostart() {
		t.Fatal(err)
	}
	if err := os.WriteFile(versionPath(), []byte("1"), 0o600); err != nil {
		t.Fatal(err)
	}
	if err := d.Install(); err != nil {
		t.Fatal(err)
	}
	if v, _ := os.ReadFile(versionPath()); number(v) != number(version) {
		t.Error("an old program was not replaced")
	}
	if err := d.Uninstall(); err != nil || d.Installed() || d.Autostart() || exists(installedPath()) {
		t.Fatal(err)
	}
}

// Windows ignores the icon if the size is not one it knows.
func TestTrayDataHasTheSizeWindowsExpects(t *testing.T) {
	if n := unsafe.Sizeof(notifyIconData{}); n != 976 {
		t.Error(n)
	}
	if loadIcon() == 0 {
		t.Error("no icon")
	}
}

func TestWindowsAcceptsTheNotification(t *testing.T) {
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()
	bar := &tray{}
	bar.start()
	defer bar.shell(2)
	if !bar.shown {
		t.Skip("no taskbar here")
	}
	bar.notes = [][2]string{{"標題", "內容"}}
	bar.handle(bar.hwnd, msgNotify, 0, 0)
	if !bar.shown {
		t.Error("refused")
	}
}
