package main

import (
	"bufio"
	"encoding/json"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// Whether the real Codex shows the list that we put there. Runs after
// TestRealPackage, which installs Codex.
func TestRealPluginList(t *testing.T) {
	file := os.Getenv("PLUGINS_ZIP")
	if file == "" {
		t.Skip("needs a real Codex and a real list")
	}
	p := newPlatform(t, "ok")
	var err error
	if p.plugins, err = os.ReadFile(file); err != nil {
		t.Fatal(err)
	}
	if p.neon, err = os.ReadFile(os.Getenv("NEON_ZIP")); err != nil {
		t.Fatal(err)
	}
	user, _ := os.UserHomeDir()
	s := NewSetup(p.URL, filepath.Join(user, ".codex"), t.TempDir(), &windowsDesktop{})
	put(t, s, map[string]string{"config.toml": configText(p.URL, "m"), "auth.json": string(keyFile(secret))})
	begun := time.Now()
	s.Plugins(false, time.Minute, nil)
	t.Logf("put in place in %s", time.Since(begun).Round(100*time.Millisecond))
	if !hasList(s) {
		t.Fatal("no list")
	}

	// The program of the desktop app; started from its own folder Windows refuses it.
	out, err := exec.Command("powershell", "-NoProfile", "-Command", "(Get-AppxPackage OpenAI.Codex).InstallLocation").Output()
	if err != nil {
		t.Fatal(err)
	}
	from, err := os.Open(filepath.Join(strings.TrimSpace(string(out)), "app", "resources", "codex.exe"))
	if err != nil {
		t.Fatal(err)
	}
	defer from.Close()
	codex := filepath.Join(t.TempDir(), "codex.exe")
	if err := writeFrom(codex, from); err != nil {
		t.Fatal(err)
	}
	cmd := exec.Command(codex, "app-server")
	in, _ := cmd.StdinPipe()
	answers, _ := cmd.StdoutPipe()
	if err := cmd.Start(); err != nil {
		t.Fatal(err)
	}
	defer func() { _ = cmd.Process.Kill(); _ = cmd.Wait() }()
	_, _ = io.WriteString(in, `{"id":1,"method":"initialize","params":{"clientInfo":{"name":"t","version":"1"}}}
{"method":"initialized"}
{"id":2,"method":"plugin/list","params":{}}
`)
	time.AfterFunc(time.Minute, func() { _ = cmd.Process.Kill() })
	for r := bufio.NewReader(answers); ; {
		line, err := r.ReadBytes('\n')
		if err != nil {
			t.Fatal("Codex did not answer")
		}
		var got struct {
			ID     int
			Result struct {
				Marketplaces []struct {
					Name    string
					Plugins []struct{ Name string }
				}
			}
		}
		if json.Unmarshal(line, &got) != nil || got.ID != 2 {
			continue
		}
		shown := map[string]bool{}
		for _, m := range got.Result.Marketplaces {
			t.Logf("%s: %d", m.Name, len(m.Plugins))
			for _, p := range m.Plugins {
				shown[p.Name] = true
			}
		}
		if len(shown) < 20 || !shown["github"] || !shown["vercel"] || !shown[neonName] {
			t.Fatalf("Codex does not show them: %v", shown)
		}
		return
	}
}
