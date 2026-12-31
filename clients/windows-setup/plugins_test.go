package main

import (
	"archive/zip"
	"bytes"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

const listV1 = "1111111111111111111111111111111111111111"

func golden(t *testing.T) []byte { // made by codex_plugins.py, compared there
	t.Helper()
	b, err := os.ReadFile(filepath.Join("testdata", "plugins.zip"))
	if err != nil {
		t.Fatal(err)
	}
	return b
}

func sha(s *Setup) string {
	b, _ := os.ReadFile(filepath.Join(s.home, ".tmp", "plugins.sha"))
	return strings.TrimSpace(string(b))
}

func putList(t *testing.T, s *Setup, name, version string) {
	t.Helper()
	path := filepath.Join(s.home, ".tmp", "plugins", ".agents", "plugins", name)
	if err := os.MkdirAll(filepath.Dir(path), 0o700); err != nil {
		t.Fatal(err)
	}
	_ = os.WriteFile(path, []byte("{}"), 0o600)
	_ = os.WriteFile(filepath.Join(s.home, ".tmp", "plugins.sha"), []byte(version+"\n"), 0o600)
}

func hasList(s *Setup) bool {
	_, err := os.Stat(filepath.Join(s.home, ".tmp", "plugins", pluginsList))
	return err == nil
}

func TestSigningInFillsTheStore(t *testing.T) {
	p := newPlatform(t, "ok")
	p.plugins = golden(t)
	s, _ := newTestSetup(t, p.URL)
	putList(t, s, "marketplace.json", "old") // what Codex falls back to
	s.SetUp(false)
	if st := finish(t, s); st.Step != "done" || !hasList(s) || sha(s) != listV1 {
		t.Fatalf("%+v %q", st, sha(s))
	}
	if left, _ := filepath.Glob(filepath.Join(s.home, ".tmp", "helper*")); len(left) != 0 {
		t.Errorf("left %v", left)
	}
	s.Plugins(false, time.Minute, nil)
	if len(p.have) != 1 {
		t.Errorf("asked again: %q", p.have)
	}
	s.Plugins(true, time.Minute, nil) // now and then: is there a newer one?
	if len(p.have) != 2 || p.have[1] != listV1 {
		t.Errorf("%q", p.have)
	}
}

func TestLeavesTheListCodexFetchedAlone(t *testing.T) {
	s, _, p := setUp(t, "ok")
	p.plugins, p.have = golden(t), nil
	putList(t, s, "api_marketplace.json", "codex's own")
	s.Plugins(true, time.Minute, nil)
	if len(p.have) != 0 || sha(s) != "codex's own" {
		t.Errorf("%q %q", p.have, sha(s))
	}
}

func TestOnOnesOwnAccountTheStoreIsNotOurs(t *testing.T) {
	s, _, p := setUp(t, "ok")
	switchTo(t, s, "own", "own")
	p.plugins, p.have = golden(t), nil
	s.Plugins(true, time.Minute, nil)
	if len(p.have) != 0 || hasList(s) {
		t.Errorf("%q", p.have)
	}
}

func TestABadListChangesNothing(t *testing.T) {
	var outside bytes.Buffer
	z := zip.NewWriter(&outside)
	_, _ = z.Create("../../evil")
	_ = z.SetComment(listV1)
	_ = z.Close()
	for name, body := range map[string][]byte{"cut off": golden(t)[:300], "outside": outside.Bytes()} {
		t.Run(name, func(t *testing.T) {
			s, _, p := setUp(t, "ok")
			p.plugins = body
			putList(t, s, "marketplace.json", "old")
			s.Plugins(false, time.Minute, nil)
			if len(p.have) == 0 || hasList(s) || sha(s) != "old" {
				t.Errorf("%q %q", p.have, sha(s))
			}
			if _, err := os.Stat(filepath.Join(s.home, "evil")); err == nil {
				t.Error("wrote outside")
			}
		})
	}
}

func (p *fakePlatform) sendPlugins(w http.ResponseWriter, r *http.Request) {
	p.have = append(p.have, r.URL.Query().Get("have"))
	switch {
	case p.plugins == nil:
		w.WriteHeader(404)
	case r.URL.Query().Get("have") == listV1:
		w.WriteHeader(204)
	default:
		_, _ = w.Write(p.plugins)
	}
}

func neonZip(t *testing.T) []byte { // made by codex_plugins.py, compared there
	t.Helper()
	b, err := os.ReadFile(filepath.Join("testdata", "neon.zip"))
	if err != nil {
		t.Fatal(err)
	}
	return b
}

func personal(t *testing.T, s *Setup) (path, text string) {
	t.Helper()
	path = filepath.Join(s.agents, "plugins", "marketplace.json")
	b, _ := os.ReadFile(path)
	return path, string(b)
}

func TestOffersNeonNextToThePersonsOwnPlugins(t *testing.T) {
	s, _, p := setUp(t, "ok")
	p.neon = neonZip(t)
	path, _ := personal(t, s)
	if err := os.MkdirAll(filepath.Dir(path), 0o700); err != nil {
		t.Fatal(err)
	}
	_ = os.WriteFile(path, []byte(`{"name":"mine","extra":1,"plugins":[{"name":"my-own","source":"./x"}]}`), 0o600)
	putList(t, s, "api_marketplace.json", "codex's own") // that one is left alone, Neon comes all the same
	s.Plugins(false, time.Minute, nil)
	_, text := personal(t, s)
	for _, want := range []string{`"mine"`, `"extra": 1`, `"my-own"`, `"neon-postgres"`} {
		if !strings.Contains(text, want) {
			t.Errorf("no %s in %s", want, text)
		}
	}
	if _, err := os.Stat(filepath.Join(s.agents, "plugins", "neon-postgres", "skills", "neon", "SKILL.md")); err != nil {
		t.Error(err)
	}
	p.hadNeon = nil
	s.Plugins(false, time.Minute, nil)
	if len(p.hadNeon) != 0 {
		t.Error("asked again")
	}
	// Whoever takes it off the list does not get it back with a newer version.
	_ = os.WriteFile(path, []byte(`{"name":"mine","plugins":[]}`), 0o600)
	_ = os.WriteFile(filepath.Join(s.agents, "plugins", "neon-postgres", neonMark), []byte("old"), 0o600)
	s.Plugins(true, time.Minute, nil)
	if _, text := personal(t, s); strings.Contains(text, "neon") || p.hadNeon[0] != "old" {
		t.Errorf("%s %q", text, p.hadNeon)
	}
}

func TestDoesNotTouchAPersonalListItCannotRead(t *testing.T) {
	s, _, p := setUp(t, "ok")
	p.neon, p.hadNeon = neonZip(t), nil
	path, _ := personal(t, s)
	_ = os.MkdirAll(filepath.Dir(path), 0o700)
	_ = os.WriteFile(path, []byte("{ // mine"), 0o600)
	s.Plugins(true, time.Minute, nil)
	if _, text := personal(t, s); text != "{ // mine" || len(p.hadNeon) != 0 {
		t.Errorf("%q", text)
	}
}

func TestRefillsTheStoreWhenAsked(t *testing.T) {
	s, d, p := setUp(t, "ok")
	p.plugins, p.neon, p.have = golden(t), neonZip(t), nil
	putList(t, s, "api_marketplace.json", "codex's own")
	d.running, d.reopened = true, 0
	s.Store(true)
	if st := finish(t, s); st.Step != "done" || !strings.Contains(st.Message, "共 3 個") || sha(s) != listV1 || d.reopened != 1 {
		t.Fatalf("%+v %q %d", st, sha(s), d.reopened)
	}
	p.plugins = nil
	s.Store(true)
	if st := finish(t, s); st.Step != "failed" || !hasList(s) {
		t.Fatalf("%+v", st)
	}
}
