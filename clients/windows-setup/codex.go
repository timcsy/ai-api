package main

import (
	"archive/zip"
	"context"
	"encoding/json"
	"encoding/xml"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"time"
)

// Codex itself: OpenAI's own offline package, as its Windows deployment guide
// describes, from its own server or from the folder this program was started in.
// Where the file came from does not matter: Windows has to accept the signature,
// which covers every byte, and the package has to be this one.
const (
	officialPlace  = "https://persistent.oaistatic.com/codex-app-prod/"
	licenseFile    = "ChatGPT-License.xml"
	codexName      = "OpenAI.Codex"
	codexPublisher = "CN=50BDFD77-8903-4850-9FFE-6E8522F64D5B"
	codexFamily    = codexName + "_2p2nqsd0c76g0"

	lagging = 7 * 24 * time.Hour // Codex updates itself; longer means it cannot
)

type Codex struct {
	Installed string `json:"installed"` // version of the desktop app, empty: none
	Latest    string `json:"latest"`
	Behind    bool   `json:"behind"`
	Pack      *Pack  `json:"pack"` // a package next to this program
	Done      int64  `json:"done"`
	Total     int64  `json:"total"`
}

type Pack struct {
	Version string `json:"version"`
	Problem string `json:"problem"`
	path    string
}

var (
	errStopped = errors.New("stopped")
	errCutOff  = errors.New("下載中斷，請檢查網路後再試一次。會從中斷的地方繼續。")
)

func older(a, b string) bool {
	numbers := func(v string) []int {
		var n []int
		for _, part := range strings.Split(v, ".") {
			i, _ := strconv.Atoi(part)
			n = append(n, i)
		}
		return n
	}
	return b != "" && slices.Compare(numbers(a), numbers(b)) < 0
}

// inspect says which version a package is, if it is Codex for this computer.
func inspect(path, machine string) (string, error) {
	unfinished := errors.New("安裝檔不完整，可能還在傳送。")
	file, err := os.Open(path)
	if err != nil {
		return "", unfinished
	}
	defer file.Close()
	info, err := file.Stat()
	if err != nil {
		return "", unfinished
	}
	start, size := int64(0), info.Size()
	if o, ok := readOnefile(file, size); ok {
		start, size = o.program, o.msix
	}
	z, err := zip.NewReader(io.NewSectionReader(file, start, size), size)
	if err != nil {
		return "", unfinished
	}
	f, err := z.Open("AppxManifest.xml")
	if err != nil {
		return "", errors.New("這不是 Codex 的安裝檔。")
	}
	defer f.Close()
	var m struct {
		Identity struct {
			Name      string `xml:",attr"`
			Publisher string `xml:",attr"`
			Version   string `xml:",attr"`
			Machine   string `xml:"ProcessorArchitecture,attr"`
		}
	}
	if err := xml.NewDecoder(io.LimitReader(f, 4<<20)).Decode(&m); err != nil {
		return "", errors.New("安裝檔讀不出來。")
	}
	switch id := m.Identity; {
	case id.Name != codexName || id.Publisher != codexPublisher:
		return "", errors.New("這不是 OpenAI 的 Codex 安裝檔。")
	case id.Machine != machine:
		return "", fmt.Errorf("這個安裝檔給 %s 的電腦用，這台是 %s。", id.Machine, machine)
	default:
		return id.Version, nil
	}
}

// look is inspect, remembered: the page asks every other second.
func (s *Setup) look(path, machine string) Pack {
	info, err := os.Stat(path)
	if err != nil {
		return Pack{Problem: "讀不到安裝檔。", path: path}
	}
	key := fmt.Sprint(path, info.Size(), info.ModTime().UnixNano(), machine)
	s.mu.Lock()
	p, ok := s.looked[key]
	s.mu.Unlock()
	if !ok {
		p.path = path
		if p.Version, err = inspect(path, machine); err != nil {
			p.Problem = err.Error()
		}
		s.mu.Lock()
		s.looked = map[string]Pack{key: p}
		s.mu.Unlock()
	}
	return p
}

func packages(dir string) []string {
	entries, _ := os.ReadDir(dir)
	var found []string
	for _, e := range entries {
		if strings.EqualFold(filepath.Ext(e.Name()), ".msix") && !e.IsDir() {
			found = append(found, filepath.Join(dir, e.Name()))
		}
	}
	return found
}

// best is the newest usable package in a folder or in a program, or why there is none.
func (s *Setup) best(source, machine string) *Pack {
	var best *Pack
	files := packages(source)
	if hasPackage(source) {
		files = []string{source}
	}
	for _, path := range files {
		p := s.look(path, machine)
		if best == nil || p.Problem == "" && (best.Problem != "" || older(best.Version, p.Version)) {
			best = &p
		}
	}
	return best
}

func (s *Setup) codex() Codex {
	s.mu.Lock()
	c := s.state.Codex
	s.mu.Unlock()
	c.Installed = s.desk.CodexVersion()
	c.Behind = c.Installed != "" && older(c.Installed, c.Latest)
	if source, err := os.ReadFile(filepath.Join(s.data, "source.txt")); err == nil {
		c.Pack = s.best(string(source), s.desk.Machine())
	}
	return c
}

// CheckCodex asks for the newest version, and says so once if this computer has
// been behind for a week.
func (s *Setup) CheckCodex() {
	var got struct{ BuildVersion string }
	b, err := s.fetch("windows-store-update.json")
	if err != nil || json.Unmarshal(b, &got) != nil {
		return
	}
	s.mu.Lock()
	s.state.Codex.Latest = got.BuildVersion
	s.mu.Unlock()

	path := filepath.Join(s.data, "behind.json")
	var since struct {
		Version string
		At      time.Time
	}
	b, _ = os.ReadFile(path)
	_ = json.Unmarshal(b, &since)
	c := s.codex()
	switch {
	case !c.Behind:
		_ = os.Remove(path)
	case since.Version != c.Installed:
		since.Version, since.At = c.Installed, s.now()
		b, _ = json.Marshal(since)
		if os.MkdirAll(s.data, 0o700) == nil {
			_ = writeFile(path, b)
		}
	case s.now().Sub(since.At) >= lagging:
		s.once("codex-"+c.Installed, "Codex 很久沒有更新", "它平常會自己更新。點這裡打開，按「更新」。")
	}
}

// GetCodex installs or updates the desktop app.
func (s *Setup) GetCodex(closeIt bool) {
	if !closeIt && s.desk.CodexVersion() != "" && s.desk.CodexRunning() {
		s.ask("close_codex")
		return
	}
	s.offerCleanup()
	s.run(func(ctx context.Context) (string, error) {
		s.stages(installing...)
		message, reopen, err := s.getCodex(ctx)
		if err == nil {
			message += s.discard()
		}
		if reopen {
			_ = s.desk.OpenCodex()
		}
		return message, err
	})
}

// lookout is how closely to look whether Codex is there by now, whoever installed it.
type lookout struct {
	every time.Duration
	grace time.Duration // for an installation that has not ended although Codex is there
	slow  time.Duration // then ask Windows whether Codex only has to be registered
	limit time.Duration
	tidy  time.Duration // for deleting the installer afterwards
}

var (
	errAppeared = errors.New("a new Codex is there")
	errGoAhead  = errors.New("the person says that Codex is there")
)

// GoAhead stops waiting for Windows.
func (s *Setup) GoAhead() {
	if s.State().Step == "installing" {
		select {
		case s.goAhead <- struct{}{}:
		default:
		}
	}
}

// lookFor ends the returned context as soon as there is a newer Codex than before.
func (s *Setup) lookFor(ctx context.Context, before string) (_ context.Context, stop func()) {
	ctx, cancel := context.WithCancelCause(ctx)
	ended := make(chan struct{})
	go func() {
		defer close(ended)
		for {
			select {
			case <-ctx.Done():
				return
			case <-time.After(s.lookout.every):
			}
			if now := s.desk.CodexVersion(); now != "" && older(before, now) {
				cancel(errAppeared)
			}
		}
	}()
	return ctx, func() { cancel(nil); <-ended }
}

// install does not rely on being told the end: the question of Windows may stay
// unseen, an installer may hang, and someone may install Codex another way.
func (s *Setup) install(ctx context.Context, path, license string) error {
	select {
	case <-s.goAhead: // of an earlier time
	default:
	}
	told := make(chan error, 1)
	s.note("installing %s", filepath.Base(path))
	go func() { told <- s.desk.InstallCodex(path, license) }()
	appeared, slow, limit := ctx.Done(), time.NewTicker(s.lookout.slow), time.After(s.lookout.limit)
	defer slow.Stop()
	var grace <-chan time.Time
	for {
		select {
		case err := <-told:
			s.note("the installer ended: %v", err)
			if err != nil {
				return err
			}
			return s.desk.RegisterCodex()
		case <-appeared:
			s.note("%v", context.Cause(ctx))
			if appeared = nil; context.Cause(ctx) == errAppeared {
				grace = time.After(s.lookout.grace)
			}
		case <-grace:
			return nil
		case <-slow.C:
			s.note("still waiting; %s; registered: %v", strings.TrimSpace(s.desk.Report()), s.desk.RegisterCodex())
		case <-s.goAhead:
			return errGoAhead
		case <-limit:
			return errors.New("Windows 一直沒有回報安裝結果。請重新開機，再打開小幫手試一次。")
		}
	}
}

// getCodex says whether it closed the app, which is then to be opened again.
func (s *Setup) getCodex(ctx context.Context) (message string, reopen bool, err error) {
	before := s.desk.CodexVersion()
	ctx, stop := s.lookFor(ctx, before)
	defer stop()
	message, reopen, err = s.bringCodex(ctx, before)
	if errors.Is(err, errGoAhead) {
		s.mu.Lock()
		s.state.Cleanup = nil // the installer may still be reading the files
		s.mu.Unlock()
		return "", reopen, nil
	}
	if err != nil && context.Cause(ctx) == errAppeared {
		_ = os.RemoveAll(filepath.Join(s.data, "download"))
		return "Codex 已經裝好。", reopen, nil
	}
	return message, reopen, err
}

func (s *Setup) bringCodex(ctx context.Context, before string) (message string, reopen bool, err error) {
	message = "Codex 已經裝好。"
	if before != "" {
		message = "Codex 已更新。"
	}
	if s.adopt(before) {
		return message, false, nil
	}
	path, license, temporary, err := s.findPackage(ctx, before)
	if err != nil {
		return "", false, err
	}
	if err := s.checked(path, s.desk.Machine()); err != nil {
		if temporary {
			_ = os.Remove(path)
		}
		return "", false, err
	}
	if before != "" && s.desk.CodexRunning() { // not before: the download takes minutes
		if reopen, err = s.close(); err != nil {
			return "", false, err
		}
	}
	if !s.adopt(before) {
		s.stage(2)
		s.set("installing", "")
		if err = s.install(ctx, path, license); err != nil {
			return "", reopen, err
		}
		if now := s.desk.CodexVersion(); now == "" || now == before {
			return "", reopen, errors.New("Windows 說已經裝好，但還看不到新的 Codex。請重新登入 Windows 再打開小幫手。")
		}
	}
	if temporary {
		_ = os.Remove(path)
	}
	return message, reopen, nil
}

// adopt takes the Codex that someone installed for the whole computer, if it is
// good enough. That needs no administrator, but the app must not be running.
func (s *Setup) adopt(before string) bool {
	if before != "" && s.desk.CodexRunning() {
		return false
	}
	if s.desk.RegisterCodex() != nil {
		return false
	}
	now, c := s.desk.CodexVersion(), s.codex()
	want := c.Latest
	if c.Pack != nil && c.Pack.Problem == "" {
		want = c.Pack.Version
	}
	return now != "" && older(before, now) && (before == "" || !older(now, want))
}

// findPackage finds a package that is newer than the installed one: next to this
// program if possible, else it is downloaded.
func (s *Setup) findPackage(ctx context.Context, installed string) (path, license string, temporary bool, err error) {
	dir := filepath.Join(s.data, "download")
	if p := s.codex().Pack; p != nil && p.Problem == "" && (installed == "" || older(installed, p.Version)) {
		if hasPackage(p.path) {
			if path, license, err = unpack(p.path, dir, s.progress("unpacking")); err != nil {
				return "", "", false, errors.New("無法取出安裝檔，請確認磁碟還有 3 GB 以上的空間。")
			}
			return path, license, true, nil
		}
		license = filepath.Join(filepath.Dir(p.path), licenseFile)
		if _, err := os.Stat(license); err != nil {
			license, err = s.license(dir)
			if err != nil {
				return "", "", false, errors.New("安裝檔旁邊少了 " + licenseFile + "，而且現在下載不到。請把它放在同一個資料夾。")
			}
		}
		return p.path, license, false, nil
	}
	if license, err = s.license(dir); err != nil {
		return "", "", false, err
	}
	path, err = s.current(ctx, dir, s.desk.Machine())
	return path, license, true, err
}

func (s *Setup) checked(path, machine string) error {
	s.stage(1)
	s.set("verifying", "")
	if _, err := inspect(path, machine); err != nil {
		return err
	}
	if s.desk.Signed(path) != nil {
		return errors.New("安裝檔沒有通過 Windows 的簽章檢查，可能損壞或被改過，所以沒有安裝。")
	}
	return nil
}

func (s *Setup) license(dir string) (string, error) {
	b, err := s.fetch(licenseFile)
	if err != nil {
		return "", errors.New("連不上 OpenAI 的下載位置，請檢查網路後再試一次。")
	}
	path := filepath.Join(dir, licenseFile)
	if err := os.MkdirAll(dir, 0o700); err != nil {
		return "", err
	}
	return path, writeFile(path, b)
}

// current puts the newest package into a folder, unless it is there already.
func (s *Setup) current(ctx context.Context, dir, machine string) (string, error) {
	s.CheckCodex()
	s.mu.Lock()
	latest := s.state.Codex.Latest
	s.mu.Unlock()
	path := filepath.Join(dir, "ChatGPT-"+machine+".msix")
	if p := s.look(path, machine); p.Problem == "" && !older(p.Version, latest) {
		return path, nil
	}
	for try := 1; ; try++ { // school and home networks drop long downloads
		err := s.download(ctx, s.official+filepath.Base(path), path)
		if !errors.Is(err, errCutOff) || try == s.tries {
			return path, err
		}
		time.Sleep(time.Duration(try) * time.Second)
	}
}

// download goes on where an earlier try stopped, if the file is still the same.
func (s *Setup) download(ctx context.Context, url, path string) error {
	const patience = time.Minute // without a single byte
	ctx, cancel := context.WithCancel(ctx)
	defer cancel()
	part, mark := path+".part", path+".etag"
	failed := func(err error) error {
		switch {
		case context.Cause(ctx) == errStopped:
			return errStopped
		case full(err):
			return errors.New("磁碟空間不足。請空出至少 3 GB 再試一次。")
		}
		return errCutOff
	}
	if err := os.MkdirAll(filepath.Dir(path), 0o700); err != nil {
		return err
	}
	f, err := os.OpenFile(part, os.O_CREATE|os.O_RDWR, 0o600)
	if err != nil {
		return failed(err)
	}
	defer f.Close()
	have, err := f.Seek(0, io.SeekEnd)
	if err != nil {
		return failed(err)
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, url, nil)
	if err != nil {
		return err
	}
	req.Header.Set("User-Agent", "codex-helper")
	if etag, err := os.ReadFile(mark); err == nil && have > 0 {
		req.Header.Set("Range", fmt.Sprintf("bytes=%d-", have))
		req.Header.Set("If-Range", string(etag))
	}
	waiting := time.AfterFunc(patience, cancel)
	defer waiting.Stop()
	resp, err := s.files.Do(req)
	if err != nil {
		return failed(err)
	}
	defer resp.Body.Close()
	switch resp.StatusCode {
	case http.StatusPartialContent:
	case http.StatusOK:
		have = 0
		if err := errors.Join(f.Truncate(0), writeFile(mark, []byte(resp.Header.Get("ETag")))); err != nil {
			return failed(err)
		}
		if _, err := f.Seek(0, io.SeekStart); err != nil {
			return failed(err)
		}
	default:
		_ = os.Remove(mark) // start again next time
		return fmt.Errorf("OpenAI 的下載位置沒有回應（%d），請稍後再試一次。", resp.StatusCode)
	}
	total := have + resp.ContentLength
	buf := make([]byte, 1<<20)
	for {
		s.mu.Lock()
		s.state.Step, s.state.Codex.Done, s.state.Codex.Total = "downloading", have, total
		s.mu.Unlock()
		n, err := resp.Body.Read(buf)
		waiting.Reset(patience)
		if _, err := f.Write(buf[:n]); err != nil {
			return failed(err)
		}
		have += int64(n)
		if err == io.EOF && have == total {
			break
		}
		if err != nil {
			return failed(err)
		}
	}
	if err := errors.Join(f.Sync(), f.Close()); err != nil {
		return failed(err)
	}
	_ = os.Remove(mark)
	return os.Rename(part, path)
}

func (s *Setup) fetch(name string) ([]byte, error) {
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, s.official+name, nil)
	if err != nil {
		return nil, err
	}
	req.Header.Set("User-Agent", "codex-helper")
	resp, err := s.files.Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return nil, errors.New(resp.Status)
	}
	return io.ReadAll(io.LimitReader(resp.Body, 1<<20))
}

func (s *Setup) Stop() {
	s.mu.Lock()
	stop := s.stop
	s.mu.Unlock()
	if stop != nil {
		stop(errStopped)
	}
}
