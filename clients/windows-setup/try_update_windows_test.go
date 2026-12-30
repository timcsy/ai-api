package main

import (
	"os"
	"path/filepath"
	"testing"
	"time"
)

func TestRealUpdate(t *testing.T) {
	old := os.Getenv("OLD_PACKAGE")
	if old == "" {
		t.Skip()
	}
	p := newPlatform(t, "ok")
	d := &windowsDesktop{}
	dir := t.TempDir()
	s := NewSetup(p.URL, filepath.Join(t.TempDir(), "h"), filepath.Join(t.TempDir(), "d"), d)
	s.pollEvery = time.Millisecond
	license, err := s.license(dir)
	if err != nil {
		t.Fatal(err)
	}
	if err := d.InstallCodex(old, license); err != nil {
		t.Fatal(err)
	}
	if err := d.RegisterCodex(); err != nil {
		t.Fatal(err)
	}
	t.Log("old:", d.CodexVersion())
	if err := d.OpenCodex(); err != nil {
		t.Fatal(err)
	}
	time.Sleep(10 * time.Second)
	t.Log("running:", d.CodexRunning())
	msix := filepath.Join(dir, "new.msix")
	join(t, filepath.Join(dir, "one.exe"), os.Getenv("NEW_PACKAGE"), license)
	_ = msix
	s.official = "http://127.0.0.1:1/"
	s.started(filepath.Join(dir, "one.exe"))
	s.Begin()
	if st := finish(t, s); st.Step != "ask_update" {
		t.Fatalf("%+v", st)
	}
	begun := time.Now()
	s.Continue(true)
	st := finish(t, s)
	t.Logf("%s: %s %q account %s, in %s", st.Codex.Installed, st.Step, st.Message, st.Account, time.Since(begun).Round(time.Second))
	if st.Step != "done" || st.Account != "platform" {
		t.Fatal(st)
	}
	time.Sleep(8 * time.Second)
	t.Log("open again:", d.CodexRunning())
	_, _ = d.CloseCodex()
}
