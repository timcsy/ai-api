package main

import (
	"os"
	"os/exec"
	"path/filepath"
	"testing"
	"time"
)

func TestMain(m *testing.M) {
	if os.Getenv("PRETEND_TO_BE_CODEX") != "" {
		time.Sleep(30 * time.Second)
		return
	}
	os.Exit(m.Run())
}

func TestSeesARunningCodex(t *testing.T) {
	if codexRunning() {
		t.Skip("a real Codex is running here")
	}
	self, err := os.ReadFile(os.Args[0])
	if err != nil {
		t.Fatal(err)
	}
	fake := filepath.Join(t.TempDir(), "Codex.exe")
	if err := os.WriteFile(fake, self, 0o700); err != nil {
		t.Fatal(err)
	}
	cmd := exec.Command(fake)
	cmd.Env = append(os.Environ(), "PRETEND_TO_BE_CODEX=1")
	if err := cmd.Start(); err != nil {
		t.Fatal(err)
	}
	defer func() { _ = cmd.Process.Kill(); _ = cmd.Wait() }()
	if !codexRunning() {
		t.Error("not seen")
	}
}
