package main

import (
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"testing"
	"time"
)

const secret = "aiapi_test-key-that-must-not-leak"

// fakePlatform is a stand-in for the gateway: it answers /device/token with each of
// `polls` in turn (the last one repeats) and /v1/models with `models`.
type fakePlatform struct {
	*httptest.Server
	polls      []string
	models     int
	authorized int
}

func newPlatform(t *testing.T, polls ...string) *fakePlatform {
	t.Helper()
	p := &fakePlatform{polls: polls, models: 200}
	mux := http.NewServeMux()
	mux.HandleFunc("POST /device/authorize", func(w http.ResponseWriter, _ *http.Request) {
		p.authorized++
		w.WriteHeader(201)
		_ = json.NewEncoder(w).Encode(map[string]any{"device_code": "dev", "user_code": "ABCD-EFGH", "interval": 0, "expires_in": 60})
	})
	mux.HandleFunc("POST /device/token", func(w http.ResponseWriter, _ *http.Request) {
		say := p.polls[0]
		if len(p.polls) > 1 {
			p.polls = p.polls[1:]
		}
		if say == "ok" {
			_ = json.NewEncoder(w).Encode(map[string]any{"token": secret, "model": "azure/gpt-x"})
			return
		}
		w.WriteHeader(400)
		_ = json.NewEncoder(w).Encode(map[string]string{"error": say})
	})
	mux.HandleFunc("GET /v1/models", func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Authorization") != "Bearer "+secret {
			w.WriteHeader(401)
			return
		}
		w.WriteHeader(p.models)
	})
	p.Server = httptest.NewServer(mux)
	t.Cleanup(p.Close)
	return p
}

func newTestSetup(t *testing.T, base string) *Setup {
	t.Helper()
	s := NewSetup(base, filepath.Join(t.TempDir(), "codex home"))
	s.codexRunning = func() bool { return false }
	s.pollEvery = time.Millisecond
	return s
}

func finish(t *testing.T, s *Setup) State {
	t.Helper()
	for range 2000 {
		if st := s.State(); !st.busy() {
			return st
		}
		time.Sleep(2 * time.Millisecond)
	}
	t.Fatalf("still busy: %+v", s.State())
	return State{}
}

func put(t *testing.T, s *Setup, files map[string]string) {
	t.Helper()
	if err := os.MkdirAll(s.home, 0o700); err != nil {
		t.Fatal(err)
	}
	for name, text := range files {
		if err := os.WriteFile(filepath.Join(s.home, name), []byte(text), 0o600); err != nil {
			t.Fatal(err)
		}
	}
}

func files(t *testing.T, s *Setup) map[string]string {
	t.Helper()
	out := map[string]string{}
	entries, _ := os.ReadDir(s.home)
	for _, e := range entries {
		b, err := os.ReadFile(filepath.Join(s.home, e.Name()))
		if err != nil {
			t.Fatal(err)
		}
		out[e.Name()] = string(b)
	}
	return out
}

func same(a, b map[string]string) bool {
	x, _ := json.Marshal(a)
	y, _ := json.Marshal(b)
	return string(x) == string(y)
}

var mine = map[string]string{"config.toml": "model = \"my-own\"\n", "auth.json": `{"tokens":"mine"}`}

func TestSetsUpCodexAndKeepsABackup(t *testing.T) {
	p := newPlatform(t, "authorization_pending", "slow_down", "ok")
	s := newTestSetup(t, p.URL)
	put(t, s, mine)
	s.Start(false)
	if st := finish(t, s); st.Step != "done" || !st.CanRestore {
		t.Fatalf("%+v", st)
	}
	got := files(t, s)
	if got["config.toml"] != configText(p.URL, "azure/gpt-x") {
		t.Errorf("config: %s", got["config.toml"])
	}
	var auth map[string]string
	if err := json.Unmarshal([]byte(got["auth.json"]), &auth); err != nil || len(auth) != 1 || auth["OPENAI_API_KEY"] != secret {
		t.Errorf("auth.json: %v", err)
	}
	backups := 0
	for name, text := range got {
		if base, _, ok := strings.Cut(name, ".bak-"); ok {
			backups++
			if text != mine[base] {
				t.Errorf("backup %s changed", name)
			}
		}
	}
	if backups != 2 || len(got) != 4 {
		t.Errorf("files: %d, backups: %d", len(got), backups)
	}
	if b, _ := json.Marshal(s.State()); strings.Contains(string(b), secret) {
		t.Error("the page can see the key")
	}
}

// One place decides what Codex needs; the one-line installer must agree.
func TestConfigIsTheSameAsTheOneLineInstaller(t *testing.T) {
	raw, err := os.ReadFile("../../src/ai_api/install/codex.ps1.tmpl")
	if err != nil {
		t.Fatal(err)
	}
	m := regexp.MustCompile(`(?s)\$block = @"\r?\n(.*?)\r?\n"@`).FindStringSubmatch(string(raw))
	if m == nil {
		t.Fatal("the installer's config block has moved")
	}
	want := strings.ReplaceAll(strings.ReplaceAll(m[1], "\r\n", "\n"), "$CcshBase", "https://x.example/v1")
	if got := configText("https://x.example", ""); got != want+"\n" {
		t.Errorf("got:\n%s\nwant:\n%s", got, want)
	}
}

func TestAModelNameCannotBreakTheConfig(t *testing.T) {
	if got := configText("https://x.example", "a\"\nb"); got != configText("https://x.example", "") {
		t.Errorf("%s", got)
	}
}

func TestNothingChangesWhenSignInDoesNotSucceed(t *testing.T) {
	for _, answer := range []string{"access_denied", "expired_token", "not_found"} {
		p := newPlatform(t, answer)
		s := newTestSetup(t, p.URL)
		put(t, s, mine)
		s.Start(false)
		if st := finish(t, s); st.Step != "failed" || st.Message == "" {
			t.Errorf("%s: %+v", answer, st)
		}
		if !same(files(t, s), mine) {
			t.Errorf("%s: files changed", answer)
		}
	}
}

func TestNothingChangesWhenTheKeyDoesNotWorkAndRetryNeedsNoNewSignIn(t *testing.T) {
	p := newPlatform(t, "ok")
	p.models = 503
	s := newTestSetup(t, p.URL)
	put(t, s, mine)
	s.Start(false)
	if st := finish(t, s); st.Step != "failed" {
		t.Fatalf("%+v", st)
	}
	if !same(files(t, s), mine) {
		t.Error("files changed")
	}
	p.models = 200
	s.Start(false)
	if st := finish(t, s); st.Step != "done" || p.authorized != 1 {
		t.Errorf("%+v, signed in %d times", st, p.authorized)
	}
}

func TestAKeyThePlatformRefusesIsNotTriedAgain(t *testing.T) {
	p := newPlatform(t, "ok")
	p.models = 401
	s := newTestSetup(t, p.URL)
	s.Start(false)
	finish(t, s)
	p.models = 200
	s.Start(false)
	if st := finish(t, s); st.Step != "done" || p.authorized != 2 {
		t.Errorf("%+v, signed in %d times", st, p.authorized)
	}
}

func TestNothingChangesWhenThePlatformCannotBeReached(t *testing.T) {
	p := newPlatform(t, "ok")
	p.Close()
	s := newTestSetup(t, p.URL)
	put(t, s, mine)
	s.Start(false)
	if st := finish(t, s); st.Step != "failed" {
		t.Errorf("%+v", st)
	}
	if !same(files(t, s), mine) {
		t.Error("files changed")
	}
}

func TestAHalfFinishedWriteIsUndone(t *testing.T) {
	for _, before := range []map[string]string{mine, {}} {
		p := newPlatform(t, "ok")
		s := newTestSetup(t, p.URL)
		put(t, s, before)
		s.write = func(path string, data []byte) error {
			if filepath.Base(path) == "auth.json" {
				return errors.New("disk full")
			}
			return writeFile(path, data)
		}
		s.Start(false)
		if st := finish(t, s); st.Step != "failed" {
			t.Errorf("%+v", st)
		}
		got := files(t, s)
		for _, name := range names {
			if got[name] != before[name] {
				t.Errorf("%s changed", name)
			}
		}
	}
}

func TestAsksToCloseCodexFirst(t *testing.T) {
	p := newPlatform(t, "ok")
	s := newTestSetup(t, p.URL)
	s.codexRunning = func() bool { return true }
	s.Start(false)
	if st := s.State(); st.Step != "close_codex" || p.authorized != 0 {
		t.Errorf("%+v", st)
	}
	s.Start(true)
	if st := finish(t, s); st.Step != "done" {
		t.Errorf("%+v", st)
	}
}

func TestRestoreGoesBackPastOurOwnSettings(t *testing.T) {
	p := newPlatform(t, "ok")
	s := newTestSetup(t, p.URL)
	put(t, s, mine)
	for range 3 { // within one second: backups must not overwrite each other
		s.Start(false)
		finish(t, s)
	}
	s.Restore(false)
	if st := s.State(); st.Step != "restored" {
		t.Fatalf("%+v", st)
	}
	got := files(t, s)
	kept := 0
	for name := range got {
		if strings.Contains(name, ".prerestore-") {
			kept++
		}
	}
	if got["config.toml"] != mine["config.toml"] || got["auth.json"] != mine["auth.json"] || kept != 2 {
		t.Errorf("restored wrong files, kept %d", kept)
	}
}

func TestRestoreUsesTheOneLineInstallersBackup(t *testing.T) {
	s := newTestSetup(t, "https://x.example")
	put(t, s, map[string]string{
		"config.toml": configText("https://x.example", ""), "auth.json": "{}",
		// Signed in before, but with no config of their own.
		"auth.json.bak-20260101-090000": "original",
	})
	s.Restore(false)
	got := files(t, s)
	if _, there := got["config.toml"]; there || got["auth.json"] != "original" {
		t.Errorf("%v", s.State())
	}
}

func TestNothingToRestore(t *testing.T) {
	s := newTestSetup(t, "https://x.example")
	ours := map[string]string{"config.toml": configText("https://x.example", ""), "config.toml.bak-20260101-090000": configText("https://x.example", "m")}
	put(t, s, ours)
	if s.State().CanRestore {
		t.Error("offers a restore that restores nothing")
	}
	s.Restore(false)
	if !same(files(t, s), ours) {
		t.Error("files changed")
	}
}

func TestNeverFollowsThePlatformElsewhere(t *testing.T) {
	reached := false
	other := httptest.NewServer(http.HandlerFunc(func(http.ResponseWriter, *http.Request) { reached = true }))
	defer other.Close()
	p := httptest.NewServer(http.RedirectHandler(other.URL, http.StatusTemporaryRedirect))
	defer p.Close()
	s := newTestSetup(t, p.URL)
	s.Start(false)
	if st := finish(t, s); st.Step != "failed" || reached {
		t.Errorf("%+v reached=%v", st, reached)
	}
}
