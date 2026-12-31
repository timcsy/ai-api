package main

import (
	"cmp"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"sync"
	"testing"
	"time"
)

const secret = "aiapi_test-key-that-must-not-leak"

// fakePlatform is a stand-in for the gateway: it answers /device/token with each of
// `polls` in turn (the last one repeats) and /v1/models with `models`.
type fakePlatform struct {
	plugins []byte // the zip offered
	neon    []byte
	hadNeon []string
	have    []string
	*httptest.Server
	polls      []string
	models     int
	authorized int
	refuse     int // answer 401 to this many requests with a key
	asked      int // for the use
	notices    string
	latest     int // version of the newest program
	ended      int // keys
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
	known := func(w http.ResponseWriter, r *http.Request) bool {
		if r.Header.Get("Authorization") == "Bearer "+secret && p.refuse == 0 {
			return true
		}
		p.refuse = max(p.refuse-1, 0)
		w.WriteHeader(401)
		return false
	}
	mux.HandleFunc("GET /v1/models", func(w http.ResponseWriter, r *http.Request) {
		if known(w, r) {
			w.WriteHeader(p.models)
		}
	})
	mux.HandleFunc("GET /v1/device/status", func(w http.ResponseWriter, r *http.Request) {
		p.asked++
		if known(w, r) {
			_, _ = fmt.Fprintf(w, `{"headline":"本月已用 80%%","notices":%s}`, cmp.Or(p.notices, "[]"))
		}
	})
	mux.HandleFunc("DELETE /v1/device", func(w http.ResponseWriter, r *http.Request) {
		if known(w, r) {
			p.ended++
			w.WriteHeader(204)
		}
	})
	mux.HandleFunc("GET /v1/device/plugins", func(w http.ResponseWriter, r *http.Request) {
		if known(w, r) {
			p.sendPlugins(w, r)
		}
	})
	mux.HandleFunc("GET /v1/device/neon", func(w http.ResponseWriter, r *http.Request) {
		if known(w, r) {
			p.hadNeon = append(p.hadNeon, r.URL.Query().Get("have"))
			switch {
			case p.neon == nil:
				w.WriteHeader(404)
			case r.URL.Query().Get("have") == listV1:
				w.WriteHeader(204)
			default:
				_, _ = w.Write(p.neon)
			}
		}
	})
	mux.HandleFunc("GET /install/windows", func(w http.ResponseWriter, _ *http.Request) {
		_, _ = fmt.Fprintf(w, `{"available":true,"url":"/install/codex-setup.exe","version":%d}`, p.latest)
	})
	p.Server = httptest.NewServer(mux)
	t.Cleanup(p.Close)
	return p
}

// fakeDesktop stands in for Windows.
type fakeDesktop struct {
	mu                   sync.Mutex // for installed and autostart: the page asks while they change
	left                 bool       // the program ended
	running, stuck       bool
	closed, reopened     int
	notes                []string
	installed, autostart bool

	version, provisioned string // of Codex, for this person and for the computer
	refuse               error
	unsigned, noShortcut bool
	shortcut             func() // before it is made
	elevated             int
	installing           func()
	opened               string
}

func (d *fakeDesktop) Machine() string      { return "x64" }
func (d *fakeDesktop) CodexVersion() string { d.mu.Lock(); defer d.mu.Unlock(); return d.version }
func (d *fakeDesktop) RegisterCodex() error {
	d.mu.Lock()
	defer d.mu.Unlock()
	if d.provisioned == "" {
		return errors.New("not there")
	}
	d.version = d.provisioned
	return nil
}
func (d *fakeDesktop) Signed(string) error {
	if d.unsigned {
		return errors.New("bad signature")
	}
	return nil
}
func (d *fakeDesktop) InstallCodex(path, _ string) error {
	if d.refuse != nil {
		return d.refuse
	}
	if d.installing != nil {
		d.installing()
	}
	d.elevated++
	p, err := inspect(path, "x64")
	d.mu.Lock()
	defer d.mu.Unlock()
	d.provisioned = p
	return err
}

func (d *fakeDesktop) CodexRunning() bool { return d.running }
func (d *fakeDesktop) CloseCodex() (bool, error) {
	if d.stuck {
		return true, errors.New("still there")
	}
	d.running = false
	d.closed++
	return true, nil
}
func (d *fakeDesktop) Report() string         { return "Windows 1" }
func (d *fakeDesktop) OpenCodex() error       { d.reopened++; return nil }
func (d *fakeDesktop) OpenURL(u string) error { d.opened = u; return nil }
func (d *fakeDesktop) Installed() bool        { d.mu.Lock(); defer d.mu.Unlock(); return d.installed }
func (d *fakeDesktop) Install() error {
	if d.shortcut != nil {
		d.shortcut()
	}
	if d.noShortcut {
		return errors.New("no")
	}
	d.mu.Lock()
	defer d.mu.Unlock()
	d.installed = true
	return nil
}
func (d *fakeDesktop) Uninstall() error {
	d.mu.Lock()
	defer d.mu.Unlock()
	d.installed, d.autostart = false, false
	return nil
}
func (d *fakeDesktop) Leave()          { d.left = true }
func (d *fakeDesktop) Autostart() bool { d.mu.Lock(); defer d.mu.Unlock(); return d.autostart }
func (d *fakeDesktop) SetAutostart(on bool) error {
	d.mu.Lock()
	defer d.mu.Unlock()
	d.autostart = on
	return nil
}
func (d *fakeDesktop) Notify(title, _ string) { d.notes = append(d.notes, title) }

func newTestSetup(t *testing.T, base string) (*Setup, *fakeDesktop) {
	t.Helper()
	d := &fakeDesktop{}
	s := NewSetup(base, filepath.Join(t.TempDir(), "codex home"), filepath.Join(t.TempDir(), "data"), d)
	s.pollEvery, s.tries = time.Millisecond, 1
	s.lookout = lookout{every: time.Millisecond, grace: 20 * time.Millisecond, slow: 50 * time.Millisecond, limit: 300 * time.Millisecond, tidy: 5 * time.Second}
	return s, d
}

func finish(t *testing.T, s *Setup) State {
	t.Helper()
	s.work.Wait()
	return s.State()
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
		if e.IsDir() {
			continue // the saved accounts
		}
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
	s, _ := newTestSetup(t, p.URL)
	put(t, s, mine)
	s.SetUp(false)
	if st := finish(t, s); st.Step != "done" || !st.OwnSaved {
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
		s, _ := newTestSetup(t, p.URL)
		put(t, s, mine)
		s.SetUp(false)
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
	s, _ := newTestSetup(t, p.URL)
	put(t, s, mine)
	s.SetUp(false)
	if st := finish(t, s); st.Step != "failed" {
		t.Fatalf("%+v", st)
	}
	if !same(files(t, s), mine) {
		t.Error("files changed")
	}
	p.models = 200
	s.SetUp(false)
	if st := finish(t, s); st.Step != "done" || p.authorized != 1 {
		t.Errorf("%+v, signed in %d times", st, p.authorized)
	}
}

func TestAKeyThePlatformRefusesIsNotTriedAgain(t *testing.T) {
	p := newPlatform(t, "ok")
	p.models = 401
	s, _ := newTestSetup(t, p.URL)
	s.SetUp(false)
	finish(t, s)
	p.models = 200
	s.SetUp(false)
	if st := finish(t, s); st.Step != "done" || p.authorized != 2 {
		t.Errorf("%+v, signed in %d times", st, p.authorized)
	}
}

func TestNothingChangesWhenThePlatformCannotBeReached(t *testing.T) {
	p := newPlatform(t, "ok")
	p.Close()
	s, _ := newTestSetup(t, p.URL)
	put(t, s, mine)
	s.SetUp(false)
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
		s, _ := newTestSetup(t, p.URL)
		put(t, s, before)
		s.write = func(path string, data []byte) error {
			if filepath.Base(path) == "auth.json" {
				return errors.New("disk full")
			}
			return writeFile(path, data)
		}
		s.SetUp(false)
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

func TestClosesCodexOnlyWhenToldTo(t *testing.T) {
	p := newPlatform(t, "ok")
	s, d := newTestSetup(t, p.URL)
	d.running = true
	s.SetUp(false)
	if st := s.State(); st.Step != "close_codex" || p.authorized != 0 || d.closed != 0 {
		t.Errorf("%+v", st)
	}
	s.SetUp(true)
	if st := finish(t, s); st.Step != "done" || d.closed != 1 || d.reopened != 1 {
		t.Errorf("%+v %+v", st, d)
	}
}

func TestChangesNothingWhileCodexCannotBeClosed(t *testing.T) {
	p := newPlatform(t, "ok")
	s, d := newTestSetup(t, p.URL)
	put(t, s, mine)
	d.running, d.stuck = true, true
	s.SetUp(true)
	if st := finish(t, s); st.Step != "failed" || p.authorized != 0 || !same(files(t, s), mine) {
		t.Errorf("%+v", st)
	}
}

func TestNeverFollowsThePlatformElsewhere(t *testing.T) {
	reached := false
	other := httptest.NewServer(http.HandlerFunc(func(http.ResponseWriter, *http.Request) { reached = true }))
	defer other.Close()
	p := httptest.NewServer(http.RedirectHandler(other.URL, http.StatusTemporaryRedirect))
	defer p.Close()
	s, _ := newTestSetup(t, p.URL)
	s.SetUp(false)
	if st := finish(t, s); st.Step != "failed" || reached {
		t.Errorf("%+v reached=%v", st, reached)
	}
}
