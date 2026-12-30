package main

import (
	"os"
	"path/filepath"
	"testing"
)

func TestUninstallLeavesCodexAsItIs(t *testing.T) {
	s, d, p := setUp(t, "ok")
	ours := current(t, s)
	d.installed, d.autostart, d.running = true, true, true
	if err := os.MkdirAll(filepath.Join(s.data, "download"), 0o700); err != nil {
		t.Fatal(err)
	}
	s.Uninstall(false)
	st := finish(t, s)
	if st.Step != "removed" || st.Installed || st.Autostart || !d.left {
		t.Fatalf("%+v %+v", st, d)
	}
	if _, err := os.Stat(s.data); err == nil {
		t.Error("its own folder is still there")
	}
	if current(t, s) != ours || d.closed != 0 || p.ended != 0 {
		t.Error("Codex was touched")
	}
}

func TestUninstallCanSignOut(t *testing.T) {
	try := func(t *testing.T, prepare func(*Setup, *fakeDesktop, *fakePlatform)) (*Setup, *fakeDesktop, *fakePlatform, State) {
		s, d, p := setUp(t, "ok")
		d.running = true
		prepare(s, d, p)
		s.Uninstall(true)
		return s, d, p, finish(t, s)
	}
	own := [2]string{mine["config.toml"], mine["auth.json"]}
	gone := func(t *testing.T, s *Setup) {
		t.Helper()
		if current(t, s) != own {
			t.Error("the own account did not come back")
		}
		if _, err := os.Stat(filepath.Join(s.home, ".codex-helper")); err == nil {
			t.Error("a key is still kept")
		}
	}
	t.Run("in use", func(t *testing.T) {
		s, d, p, st := try(t, func(*Setup, *fakeDesktop, *fakePlatform) {})
		gone(t, s)
		if st.Step != "removed" || p.ended != 1 || d.closed != 1 || d.reopened != 1 {
			t.Errorf("%+v %d %+v", st, p.ended, d)
		}
	})
	t.Run("the other account in use", func(t *testing.T) {
		s, d, p, st := try(t, func(s *Setup, d *fakeDesktop, _ *fakePlatform) {
			switchTo(t, s, "own", "own")
			d.running, d.closed, d.reopened = true, 0, 0
		})
		gone(t, s)
		if st.Step != "removed" || p.ended != 1 || d.closed != 0 {
			t.Errorf("%+v %d %+v", st, p.ended, d)
		}
	})
	t.Run("offline", func(t *testing.T) {
		s, d, _, st := try(t, func(_ *Setup, _ *fakeDesktop, p *fakePlatform) { p.Close() })
		gone(t, s)
		if st.Step != "removed" || st.Message == "" || !d.left {
			t.Errorf("%+v", st)
		}
	})
	t.Run("Codex cannot be closed", func(t *testing.T) {
		s, d, p, st := try(t, func(_ *Setup, d *fakeDesktop, _ *fakePlatform) { d.installed, d.stuck = true, true })
		if st.Step != "failed" || !st.Installed || st.Account != "platform" || p.ended != 0 || d.left {
			t.Errorf("%+v %+v", st, d)
		}
		_ = s
	})
}

func TestUninstallAsksFirst(t *testing.T) {
	s, d, _ := setUp(t, "ok")
	d.installed = true
	s.ask("ask_remove")
	if st := s.State(); st.Step != "ask_remove" || !st.Installed {
		t.Fatalf("%+v", st)
	}
	s.Keep()
	if st := s.State(); st.Step != "ready" || !st.Installed {
		t.Fatalf("%+v", st)
	}
}
