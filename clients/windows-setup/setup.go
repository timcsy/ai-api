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
	"strings"
	"sync"
	"time"
)

// The files that decide who Codex talks to, in the order they are written.
var names = []string{"config.toml", "auth.json"}

const stamp = "20060102-150405" // same backup names as the one-line installer

// Desktop is what the program needs from Windows (faked in the tests).
type Desktop interface {
	CodexRunning() bool
	CloseCodex() (appWasOpen bool, err error)
	OpenCodex() error
	OpenURL(url string) error // or a folder

	Machine() string      // x64 or arm64
	CodexVersion() string // of the desktop app this person has, or empty
	RegisterCodex() error // gives this person the one the computer has
	Signed(path string) error
	InstallCodex(path, license string) error // for the computer; asks for an administrator

	Installed() bool
	Install() error
	Uninstall() error
	Leave() // ends the program, once the page has shown the last words
	Autostart() bool
	SetAutostart(on bool) error
	Notify(title, text string)
	Report() string // what else may explain a problem: Windows, installers that run
}

// State is all the page ever sees. It never holds a key.
type State struct {
	Version    int             `json:"version"` // of this program
	Step       string          `json:"step"`
	Message    string          `json:"message"`
	Link       string          `json:"link,omitempty"`
	Code       string          `json:"code,omitempty"`
	Running    bool            `json:"running"`
	Account    string          `json:"account"` // platform, own, none
	OwnSaved   bool            `json:"own_saved"`
	Usage      json.RawMessage `json:"usage"` // as the platform sent it
	UsageAt    int64           `json:"usage_at"`
	UsageError string          `json:"usage_error"`
	Own        *Own            `json:"own_use"` // null: not known
	Installed  bool            `json:"installed"`
	Autostart  bool            `json:"autostart"`
	Newer      string          `json:"newer"`
	Codex      Codex           `json:"codex"`
	Stages     []string        `json:"stages"` // of a longer job, and which one it is at
	Stage      int             `json:"stage"`
	Cleanup    *bool           `json:"cleanup"` // delete the installer afterwards? null: not a question here
}

func (s State) busy() bool {
	switch s.Step {
	case "closing", "waiting", "checking", "downloading", "unpacking", "verifying", "installing", "plugins":
		return true
	}
	return false
}

type Setup struct {
	base, home, data string
	agents           string // where Codex looks for a person's own plugins
	client           *http.Client
	desk             Desktop
	write            func(path string, data []byte) error
	pollEvery        time.Duration // 0: what the platform asks for
	official         string        // where OpenAI keeps its packages
	files            *http.Client  // for that place only; it never sees a key
	now              func() time.Time
	tries            int // of a download that is cut off
	lookout          lookout
	goAhead          chan struct{} // the person says that Codex is there

	mu           sync.Mutex
	state        State // Step, Message, Link, Code, Usage*, Newer; the rest is looked up
	looked       map[string]Pack
	stop         context.CancelCauseFunc
	token, model string // a new sign-in not yet written, kept so that a retry needs no other

	asking sync.Mutex     // one question about the use at a time
	work   sync.WaitGroup // the change under way
	list   sync.Mutex     // Codex's plugin list is being put in place
}

func NewSetup(base, home, data string, desk Desktop) *Setup {
	return &Setup{
		base:   strings.TrimRight(base, "/"),
		home:   home,
		data:   data,
		agents: filepath.Join(filepath.Dir(home), ".agents"),
		desk:   desk,
		client: &http.Client{
			Timeout: 30 * time.Second,
			// The key goes to the platform and nowhere else.
			CheckRedirect: func(*http.Request, []*http.Request) error {
				return errors.New("redirect refused")
			},
		},
		write:    writeFile,
		official: officialPlace,
		files:    &http.Client{},
		now:      time.Now,
		tries:    5,
		goAhead:  make(chan struct{}, 1),
		lookout:  lookout{every: 2 * time.Second, grace: time.Minute, slow: 2 * time.Minute, limit: 20 * time.Minute, tidy: 30 * time.Second},
		state:    State{Step: "ready"},
	}
}

func (s *Setup) State() State {
	s.mu.Lock()
	st := s.state
	s.mu.Unlock()
	st.Version = number(version)
	st.Running = s.desk.CodexRunning()
	st.Account = s.account()
	st.OwnSaved = len(s.ownFiles()) > 0
	st.Installed = s.desk.Installed()
	st.Autostart = s.desk.Autostart()
	st.Codex = s.codex()
	return st
}

func (s *Setup) set(step, message string) {
	s.mu.Lock()
	s.state.Step, s.state.Message, s.state.Link, s.state.Code = step, message, "", ""
	s.mu.Unlock()
}

// stages names the parts of a longer job; none means that it is over.
func (s *Setup) stages(names ...string) {
	s.mu.Lock()
	s.state.Stages, s.state.Stage = names, 0
	s.mu.Unlock()
}

func (s *Setup) stage(n int) {
	s.mu.Lock()
	s.state.Stage = n
	s.mu.Unlock()
}

// progress shows a step of which the size is known.
func (s *Setup) progress(step string) func(done, total int64) {
	return func(done, total int64) {
		s.mu.Lock()
		s.state.Step, s.state.Codex.Done, s.state.Codex.Total = step, done, total
		s.mu.Unlock()
	}
}

// counter tells how much has been read through it.
type counter struct {
	io.Reader
	done, total int64
	show        func(done, total int64)
}

func (c *counter) Read(b []byte) (int, error) {
	n, err := c.Reader.Read(b)
	c.done += int64(n)
	if c.show != nil {
		c.show(c.done, c.total)
	}
	return n, err
}

// next is returned by work that ends in a step other than "done".
type next string

func (n next) Error() string { return string(n) }

// run does one thing at a time, in the background.
func (s *Setup) run(work func(context.Context) (string, error)) {
	ctx, cancel := context.WithCancelCause(context.Background())
	s.mu.Lock()
	if s.state.busy() {
		s.mu.Unlock()
		cancel(nil)
		return
	}
	s.state.Step, s.state.Message, s.state.Link, s.state.Code = "checking", "", "", ""
	s.stop = cancel
	s.mu.Unlock()
	s.work.Go(func() {
		defer cancel(nil)
		message, err := work(ctx)
		s.stages()
		var then next
		if !errors.As(err, &then) { // not after uninstalling: nothing of us stays
			s.note("over: %q %v", message, err)
		}
		switch {
		case errors.Is(err, errStopped):
			s.set("ready", "")
		case errors.As(err, &then):
			s.set(string(then), message)
		case err != nil:
			s.set("failed", err.Error())
		default:
			s.set("done", message)
			s.Refresh()
		}
	})
}

// ask waits for the person, unless something is under way.
func (s *Setup) ask(step string) {
	s.mu.Lock()
	busy := s.state.busy()
	s.mu.Unlock()
	if !busy {
		s.set(step, "")
	}
}

func (s *Setup) close() (reopen bool, err error) {
	s.set("closing", "")
	if reopen, err = s.desk.CloseCodex(); err != nil {
		return false, errors.New("Codex 關不掉。請自己關閉它，包含右下角的圖示和編輯器裡的 Codex，再試一次。" + unchanged)
	}
	s.set("checking", "")
	return reopen, nil
}

// do changes the settings, with Codex closed. It closes Codex only when told to:
// `closeIt` means the person pressed a button that says so.
func (s *Setup) do(closeIt bool, change func() (string, error)) {
	running := s.desk.CodexRunning()
	if running && !closeIt {
		s.ask("close_codex")
		return
	}
	s.run(func(context.Context) (string, error) {
		// The first account on this computer: what comes next is Codex itself.
		reopen := s.account() == "none" && s.desk.CodexVersion() != ""
		if running {
			wasOpen, err := s.close()
			if err != nil {
				return "", err
			}
			reopen = reopen || wasOpen
		}
		message, err := change()
		if err == nil {
			s.Plugins(false, time.Minute, s.progress("plugins"))
		}
		if err == nil && reopen && s.desk.OpenCodex() != nil {
			message += "請自己打開 Codex。"
		}
		return message, err
	})
}

// SetUp signs in and writes clean settings for the platform. Whoever signed in
// before is kept: as our own copy, and as the one-line installer's kind of backup.
func (s *Setup) SetUp(closeIt bool) {
	s.do(closeIt, s.setUp)
}

func (s *Setup) setUp() (string, error) {
	if err := s.signedIn(); err != nil {
		return "", err
	}
	if err := s.apply("bak", s.fresh()); err != nil {
		return "", err
	}
	s.token = ""
	return "設定完成，Codex 現在使用本平台。", nil
}

func (s *Setup) fresh() map[string][]byte {
	return map[string][]byte{"config.toml": []byte(configText(s.base, s.model)), "auth.json": keyFile(s.token)}
}

func keyFile(key string) []byte {
	b, _ := json.Marshal(map[string]string{"OPENAI_API_KEY": key})
	return b
}

// signedIn makes sure s.token is a key that works; it asks the person if needed.
func (s *Setup) signedIn() error {
	if s.token == "" {
		if err := s.signIn(); err != nil {
			return err
		}
	}
	s.set("checking", "")
	works, err := s.works(s.token)
	if err != nil {
		return err
	}
	if !works {
		s.token = ""
		return errors.New("平台沒有接受這次登入，請再試一次並重新登入。" + unchanged)
	}
	return nil
}

// works: false means the platform refuses the key; an error means it could not say.
func (s *Setup) works(key string) (bool, error) {
	switch status, err := s.call("GET", "/v1/models", key, nil, nil); {
	case err != nil:
		return false, errors.New("連不上平台，請檢查網路後再試一次。" + unchanged)
	case status == http.StatusUnauthorized || status == http.StatusForbidden:
		return false, nil
	case status != http.StatusOK:
		return false, fmt.Errorf("平台暫時沒有回應（%d），請稍後再試一次。%s", status, unchanged)
	}
	return true, nil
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
	status, err := s.call("POST", "/device/authorize", "", map[string]string{"device_label": "Codex on " + host}, &auth)
	if err != nil || status != http.StatusCreated || auth.DeviceCode == "" {
		return errors.New("連不上平台，請檢查網路後再試一次。" + unchanged)
	}
	s.mu.Lock()
	s.state.Step, s.state.Code = "waiting", auth.UserCode
	s.state.Link = s.base + "/device?code=" + url.QueryEscape(auth.UserCode)
	s.mu.Unlock()
	wait := time.Duration(max(auth.Interval, 1)) * time.Second
	if s.pollEvery > 0 {
		wait = s.pollEvery
	}
	expired := errors.New("登入等太久，代碼已經過期，請再試一次。" + unchanged)
	for end := time.Now().Add(time.Duration(auth.ExpiresIn) * time.Second); time.Now().Before(end); {
		time.Sleep(wait)
		var got struct{ Token, Model, Error string }
		if status, err = s.call("POST", "/device/token", "", map[string]string{"device_code": auth.DeviceCode}, &got); err != nil {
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

func (s *Setup) call(method, path, key string, body, into any) (int, error) {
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
	}
	if key != "" {
		req.Header.Set("Authorization", "Bearer "+key)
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
