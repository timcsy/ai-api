package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"sync"
	"time"
)

// The files that decide who Codex talks to, in the order they are written.
var names = []string{"config.toml", "auth.json"}

const stamp = "20060102-150405" // same backup names as the one-line installer

// State is all the page ever sees. It never holds the key.
type State struct {
	Step       string `json:"step"`
	Message    string `json:"message"`
	Link       string `json:"link,omitempty"`
	Code       string `json:"code,omitempty"`
	Running    bool   `json:"running"`
	CanRestore bool   `json:"can_restore"`
}

func (s State) busy() bool { return s.Step == "waiting" || s.Step == "checking" }

type Setup struct {
	base, home   string
	client       *http.Client
	codexRunning func() bool
	write        func(path string, data []byte) error
	pollEvery    time.Duration // 0: what the platform asks for

	mu           sync.Mutex
	state        State
	token, model string // kept so that a retry needs no new sign-in
}

func NewSetup(base, home string) *Setup {
	return &Setup{
		base: strings.TrimRight(base, "/"),
		home: home,
		client: &http.Client{
			Timeout: 30 * time.Second,
			// The key goes to the platform and nowhere else.
			CheckRedirect: func(*http.Request, []*http.Request) error {
				return errors.New("redirect refused")
			},
		},
		codexRunning: codexRunning,
		write:        writeFile,
		state:        State{Step: "ready"},
	}
}

func (s *Setup) State() State {
	s.mu.Lock()
	st := s.state
	s.mu.Unlock()
	if !st.busy() {
		st.Running = s.codexRunning()
		st.CanRestore = s.original() != ""
	}
	return st
}

func (s *Setup) set(st State) {
	s.mu.Lock()
	s.state = st
	s.mu.Unlock()
}

func (s *Setup) fail(message string) { s.set(State{Step: "failed", Message: message}) }

// begin claims the program for one action; false if one is under way.
func (s *Setup) begin(force bool) bool {
	running := !force && s.codexRunning()
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.state.busy() {
		return false
	}
	if running {
		s.state = State{Step: "close_codex"}
		return false
	}
	s.state = State{Step: "checking"}
	return true
}

// Start signs in, proves that the key works, and only then touches any file.
func (s *Setup) Start(force bool) {
	if s.begin(force) {
		go s.run()
	}
}

func (s *Setup) run() {
	if s.token == "" {
		if err := s.signIn(); err != nil {
			s.fail(err.Error())
			return
		}
	}
	s.set(State{Step: "checking"})
	switch status, err := s.call("GET", "/v1/models", nil, nil); {
	case err != nil:
		s.fail("連不上平台，請檢查網路後再試一次。" + unchanged)
		return
	case status == http.StatusUnauthorized || status == http.StatusForbidden:
		s.token = ""
		s.fail("平台沒有接受這次登入，請再試一次並重新登入。" + unchanged)
		return
	case status != http.StatusOK:
		s.fail(fmt.Sprintf("平台暫時沒有回應（%d），請稍後再試一次。%s", status, unchanged))
		return
	}
	auth, _ := json.Marshal(map[string]string{"OPENAI_API_KEY": s.token})
	err := s.replace("bak", map[string][]byte{"config.toml": []byte(configText(s.base, s.model)), "auth.json": auth})
	if err != nil {
		s.fail(err.Error())
		return
	}
	s.set(State{Step: "done"})
}

const unchanged = "你原本的 Codex 設定沒有改變。"

func (s *Setup) signIn() error {
	host, _ := os.Hostname()
	var auth struct {
		DeviceCode string `json:"device_code"`
		UserCode   string `json:"user_code"`
		Interval   int    `json:"interval"`
		ExpiresIn  int    `json:"expires_in"`
	}
	status, err := s.call("POST", "/device/authorize", map[string]string{"device_label": "Codex on " + host}, &auth)
	if err != nil || status != http.StatusCreated || auth.DeviceCode == "" {
		return errors.New("連不上平台，請檢查網路後再試一次。" + unchanged)
	}
	s.set(State{Step: "waiting", Code: auth.UserCode, Link: s.base + "/device?code=" + url.QueryEscape(auth.UserCode)})
	wait := time.Duration(max(auth.Interval, 1)) * time.Second
	if s.pollEvery > 0 {
		wait = s.pollEvery
	}
	expired := errors.New("登入等太久，代碼已經過期，請再試一次。" + unchanged)
	for end := time.Now().Add(time.Duration(auth.ExpiresIn) * time.Second); time.Now().Before(end); {
		time.Sleep(wait)
		var got struct{ Token, Model, Error string }
		if status, err = s.call("POST", "/device/token", map[string]string{"device_code": auth.DeviceCode}, &got); err != nil {
			continue // a dropped connection: keep asking until the code expires
		}
		switch {
		case got.Token != "":
			s.token, s.model = got.Token, got.Model
			return nil
		case got.Error == "access_denied":
			return errors.New("你在登入頁按了拒絕。" + unchanged)
		case got.Error == "expired_token" || got.Error == "not_found":
			return expired
		case got.Error == "slow_down" && s.pollEvery == 0:
			wait += 5 * time.Second
		}
	}
	return expired
}

func (s *Setup) call(method, path string, body, into any) (int, error) {
	var send io.Reader
	if body != nil {
		b, err := json.Marshal(body)
		if err != nil {
			return 0, err
		}
		send = bytes.NewReader(b)
	}
	req, err := http.NewRequestWithContext(context.Background(), method, s.base+path, send)
	if err != nil {
		return 0, err
	}
	if body != nil {
		req.Header.Set("Content-Type", "application/json")
	} else {
		req.Header.Set("Authorization", "Bearer "+s.token)
	}
	res, err := s.client.Do(req)
	if err != nil {
		return 0, err
	}
	defer res.Body.Close()
	if into != nil {
		_ = json.NewDecoder(io.LimitReader(res.Body, 1<<20)).Decode(into)
	}
	return res.StatusCode, nil
}

var plainModel = regexp.MustCompile(`^[\w./:-]+$`)

// configText must match the block in src/ai_api/install/codex.ps1.tmpl (tested).
func configText(base, model string) string {
	head := ""
	if plainModel.MatchString(model) {
		head = fmt.Sprintf("model = %q\n", model)
	}
	return head + strings.ReplaceAll(`model_provider = "ccsh"
# Also route pre-switch (openai-pinned) chats here, not api.openai.com, so our
# key is never sent to OpenAI and old conversations keep working.
openai_base_url = "$URL"

[model_providers.ccsh]
name = "CCSH"
base_url = "$URL"
wire_api = "responses"
requires_openai_auth = true
supports_websockets = false
`, "$URL", base+"/v1")
}

// replace saves the current files as <name>.<kind>-<time>, then writes the new
// ones; a name left out of `files` is removed. On any error all is put back.
func (s *Setup) replace(kind string, files map[string][]byte) error {
	broken := func(what string) error {
		return fmt.Errorf("%s請確認 %s 可以寫入。%s", what, s.home, unchanged)
	}
	if err := os.MkdirAll(s.home, 0o700); err != nil {
		return broken("無法建立 Codex 設定資料夾。")
	}
	before := map[string][]byte{}
	for _, name := range names {
		b, err := os.ReadFile(filepath.Join(s.home, name))
		if err == nil {
			before[name] = b
		} else if !errors.Is(err, os.ErrNotExist) {
			return broken("讀不到原本的設定。")
		}
	}
	if err := s.keep(kind, before); err != nil {
		return broken("無法備份原本的設定。")
	}
	for _, name := range names {
		path := filepath.Join(s.home, name)
		var err error
		if data, ok := files[name]; ok {
			err = s.write(path, data)
		} else if err = os.Remove(path); errors.Is(err, os.ErrNotExist) {
			err = nil
		}
		if err == nil {
			continue
		}
		for _, name := range names {
			path := filepath.Join(s.home, name)
			var undo error
			if old, was := before[name]; was {
				undo = writeFile(path, old)
			} else if undo = os.Remove(path); errors.Is(undo, os.ErrNotExist) {
				undo = nil
			}
			if undo != nil {
				return fmt.Errorf("寫入設定時中斷，而且無法自動復原。原本的設定備份在 %s，檔名含有「.%s-」。", s.home, kind)
			}
		}
		return broken("寫入設定失敗。")
	}
	return nil
}

// keep never overwrites an earlier copy: the next free second is used instead.
func (s *Setup) keep(kind string, files map[string][]byte) error {
	at := time.Now()
	name := func(n string) string { return filepath.Join(s.home, n+"."+kind+"-"+at.Format(stamp)) }
	for slices.ContainsFunc(names, func(n string) bool { _, err := os.Lstat(name(n)); return err == nil }) {
		at = at.Add(time.Second)
	}
	for n, data := range files {
		if err := writeFile(name(n), data); err != nil {
			return err
		}
	}
	return nil
}

// original is the time of the newest backup that is not this platform's own
// settings ("" if none). Set up twice, and the newest backup is ours.
func (s *Setup) original() string {
	entries, _ := os.ReadDir(s.home)
	var times []string
	for _, e := range entries {
		if n, at, ok := strings.Cut(e.Name(), ".bak-"); ok && slices.Contains(names, n) {
			times = append(times, at)
		}
	}
	slices.Sort(times)
	slices.Reverse(times)
	for _, at := range times {
		config, err := os.ReadFile(filepath.Join(s.home, "config.toml.bak-"+at))
		if (err == nil || errors.Is(err, os.ErrNotExist)) && !bytes.Contains(config, []byte(s.base+"/")) {
			return at
		}
	}
	return ""
}

func (s *Setup) Restore(force bool) {
	if !s.begin(force) {
		return
	}
	at := s.original()
	if at == "" {
		s.fail("找不到可以還原的備份。" + unchanged)
		return
	}
	files := map[string][]byte{}
	for _, name := range names {
		b, err := os.ReadFile(filepath.Join(s.home, name+".bak-"+at))
		if err == nil {
			files[name] = b
		} else if !errors.Is(err, os.ErrNotExist) {
			s.fail("讀不到備份。" + unchanged)
			return
		}
	}
	if err := s.replace("prerestore", files); err != nil {
		s.fail(err.Error())
		return
	}
	s.set(State{Step: "restored"})
}

// writeFile replaces the file in one step, so Codex never reads half of it.
func writeFile(path string, data []byte) error {
	tmp, err := os.CreateTemp(filepath.Dir(path), ".codex-setup-*") // readable by the owner only
	if err != nil {
		return err
	}
	defer os.Remove(tmp.Name())
	_, err = tmp.Write(data)
	if err = errors.Join(err, tmp.Close()); err != nil {
		return err
	}
	return os.Rename(tmp.Name(), path)
}
