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
	if len(os.Args) > 1 && os.Args[1] == installOnly {
		os.Exit(installForAll(os.Args[2:]))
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

// The real package from OpenAI, on a computer without Codex: what a teacher and
// a student do, then what the switch does to the real app.
func TestRealPackage(t *testing.T) {
	if os.Getenv("REAL_PACKAGE") == "" {
		t.Skip("downloads 850 MB and installs Codex")
	}
	d := &windowsDesktop{}
	if v := d.CodexVersion(); v != "" {
		t.Fatalf("already has %s", v)
	}
	teacher := NewSetup("http://127.0.0.1:1", t.TempDir(), t.TempDir(), d)
	teacher.MakePack()
	if st := finish(t, teacher); st.Step != "done" {
		t.Fatalf("pack: %+v", st)
	}
	dir := filepath.Join(d.Downloads(), packFolder)
	path := packages(dir)[0]

	student := NewSetup("http://127.0.0.1:1", t.TempDir(), t.TempDir(), d)
	student.official = "http://127.0.0.1:1/" // no network
	student.startedFrom(dir)
	flip := func() {
		f, err := os.OpenFile(path, os.O_RDWR, 0)
		if err != nil {
			t.Fatal(err)
		}
		defer f.Close()
		b := make([]byte, 1)
		_, _ = f.ReadAt(b, 400_000_000)
		b[0] ^= 1
		_, _ = f.WriteAt(b, 400_000_000)
	}
	flip()
	if code := installForAll([]string{path}); code != exitRefused {
		t.Fatalf("changed file: %d", code)
	}
	student.GetCodex(false)
	if st := finish(t, student); st.Step != "failed" || d.CodexVersion() != "" {
		t.Fatalf("changed file: %+v", st)
	}
	flip()
	begun := time.Now()
	student.GetCodex(false)
	st := finish(t, student)
	t.Logf("installed %s in %s", st.Codex.Installed, time.Since(begun).Round(time.Second))
	if st.Step != "done" || st.Codex.Installed == "" {
		t.Fatalf("install: %+v", st)
	}

	for round := range 2 {
		if err := d.OpenCodex(); err != nil {
			t.Fatal(err)
		}
		for i := 0; !d.CodexRunning(); i++ {
			if i > 60 {
				t.Fatal("Codex did not start")
			}
			time.Sleep(500 * time.Millisecond)
		}
		time.Sleep(8 * time.Second)
		begun = time.Now()
		app, err := d.CloseCodex()
		t.Logf("round %d: closed in %s", round, time.Since(begun).Round(100*time.Millisecond))
		if !app || err != nil {
			t.Fatalf("%v %v", app, err)
		}
		time.Sleep(3 * time.Second)
		if d.CodexRunning() {
			t.Fatalf("came back: %+v", codexProcesses())
		}
	}
}
