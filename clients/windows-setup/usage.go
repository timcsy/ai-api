package main

import (
	"bytes"
	"crypto/sha256"
	_ "embed"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"net/http"
	"os"
	"path/filepath"
	"slices"
	"strconv"
	"time"
)

// Raise version.txt with every change people should get: the program tells them,
// and a newer download replaces the installed one.
//
//go:embed version.txt
var version []byte

func number(b []byte) int {
	n, _ := strconv.Atoi(string(bytes.TrimSpace(b)))
	return n
}

const (
	askEvery   = 10 // minutes
	newerEvery = 6 * time.Hour
)

// watch keeps the numbers fresh and lets notifications through while no page is open.
func (s *Setup) watch() {
	var newer time.Time
	for i := 0; ; i++ {
		if i > 0 {
			time.Sleep(time.Minute)
		}
		s.CheckOwn() // on this computer only
		if i%askEvery != 0 {
			continue
		}
		due := time.Since(newer) >= newerEvery
		if due {
			s.CheckNewer()
			s.CheckCodex()
			newer = time.Now()
		}
		s.Refresh()
		s.Plugins(due, 10*time.Minute, nil)
	}
}

// Refresh asks the platform how much has been used. The platform decides what is
// worth a notification; each is shown once, and only while its account is in use.
func (s *Setup) Refresh() {
	s.asking.Lock()
	defer s.asking.Unlock()
	account, dir := s.account(), s.home
	if account != "platform" {
		dir = s.slot("platform")
	}
	files, _ := read(dir)
	key := keyIn(files["auth.json"])
	if key == "" || !s.ours(files["config.toml"]) {
		s.used(nil, "")
		return
	}
	var raw json.RawMessage
	status, err := s.call("GET", "/v1/device/status", key, nil, &raw)
	switch {
	case err == nil && status == http.StatusOK && raw != nil:
		s.used(raw, "")
	case status == http.StatusUnauthorized:
		s.used(nil, "signed_out")
	case status == http.StatusForbidden: // a key from before sign-ins were told apart
		s.used(nil, "sign_in_again")
		return
	default:
		s.mu.Lock()
		s.state.UsageError = "offline" // the last numbers still say something
		s.mu.Unlock()
		return
	}
	if account != "platform" {
		return
	}
	var got struct {
		Notices []struct{ ID, Title, Text string }
	}
	_ = json.Unmarshal(raw, &got)
	for _, n := range got.Notices {
		s.once(n.ID, n.Title, n.Text)
	}
	if status == http.StatusUnauthorized {
		sum := sha256.Sum256([]byte(key))
		s.once("signed-out-"+hex.EncodeToString(sum[:6]), "需要重新登入", "Codex 在這台電腦的登入已經結束。點這裡重新登入。")
	}
}

func (s *Setup) used(raw json.RawMessage, problem string) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.state.Usage, s.state.UsageAt, s.state.UsageError = raw, time.Now().Unix(), problem
}

func (s *Setup) once(id, title, text string) {
	path := filepath.Join(s.data, "seen.json")
	var seen []string
	b, _ := os.ReadFile(path)
	_ = json.Unmarshal(b, &seen)
	if slices.Contains(seen, id) {
		return
	}
	seen = append(seen, id)
	b, _ = json.Marshal(seen[max(0, len(seen)-100):])
	if os.MkdirAll(s.data, 0o700) != nil || writeFile(path, b) != nil {
		return // better silent than the same message every ten minutes
	}
	s.desk.Notify(title, text)
}

// CheckNewer compares this program with the one the platform hands out now.
func (s *Setup) CheckNewer() {
	var got struct {
		Available bool
		URL       string
		Version   int
	}
	if status, err := s.call("GET", "/install/windows", "", nil, &got); err != nil || status != http.StatusOK {
		return
	}
	newer := ""
	if got.Available && got.Version > number(version) {
		newer = s.base + got.URL
	}
	s.mu.Lock()
	s.state.Newer = newer
	s.mu.Unlock()
	if newer != "" {
		s.once(fmt.Sprintf("newer-%d", got.Version), "Codex 小幫手有新版", "點這裡打開後可以下載。")
	}
}
