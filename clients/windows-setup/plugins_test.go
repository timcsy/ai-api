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
