package main

import (
	"archive/zip"
	"bytes"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// msix makes a file that looks like a package; `pad` makes it bigger.
func msix(t *testing.T, name, publisher, arch, version string, pad int) []byte {
	t.Helper()
	var b bytes.Buffer
	z := zip.NewWriter(&b)
	w, _ := z.Create("AppxManifest.xml")
	_, _ = fmt.Fprintf(w, `<?xml version="1.0"?><Package xmlns="http://schemas.microsoft.com/appx/manifest/foundation/windows10"><Identity Name=%q ProcessorArchitecture=%q Version=%q Publisher=%q /></Package>`, name, arch, version, publisher)
	w, _ = z.CreateHeader(&zip.FileHeader{Name: "app/pad", Method: zip.Store})
	_, _ = w.Write(bytes.Repeat([]byte("x"), pad))
	if err := z.Close(); err != nil {
		t.Fatal(err)
	}
	return b.Bytes()
}

func codexMsix(t *testing.T, version string) []byte {
	return msix(t, codexName, codexPublisher, "x64", version, 100_000)
}

// fakeOfficial is OpenAI's download place.
type fakeOfficial struct {
	*httptest.Server
	latest  string
	file    []byte
	cut     int // break the connection after this many bytes, once
	ranges  []string
	leaks   int
	fetched int
}

func newOfficial(t *testing.T, s *Setup, version string) *fakeOfficial {
	t.Helper()
	o := &fakeOfficial{latest: version, file: codexMsix(t, version)}
	mux := http.NewServeMux()
	mux.HandleFunc("GET /windows-store-update.json", func(w http.ResponseWriter, _ *http.Request) {
		_, _ = fmt.Fprintf(w, `{"buildVersion":%q}`, o.latest)
	})
	mux.HandleFunc("GET /ChatGPT-License.xml", func(w http.ResponseWriter, _ *http.Request) { _, _ = w.Write([]byte("<License/>")) })
	mux.HandleFunc("GET /ChatGPT-x64.msix", func(w http.ResponseWriter, r *http.Request) {
		o.fetched++
		o.ranges = append(o.ranges, r.Header.Get("Range"))
		if r.Header.Get("Authorization") != "" {
			o.leaks++
		}
		w.Header().Set("ETag", `"`+o.latest+`"`)
		if o.cut > 0 {
			n := o.cut
			o.cut = 0
			w.Header().Set("Content-Length", fmt.Sprint(len(o.file)))
			_, _ = w.Write(o.file[:n])
			panic(http.ErrAbortHandler)
		}
		http.ServeContent(w, r, "", time.Time{}, bytes.NewReader(o.file))
	})
	o.Server = httptest.NewServer(mux)
	t.Cleanup(o.Close)
	s.official = o.URL + "/"
	return o
}

func beside(t *testing.T, s *Setup, name string, data []byte) string {
	t.Helper()
	dir := filepath.Join(t.TempDir(), "給學生")
	if err := os.MkdirAll(dir, 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, name), data, 0o600); err != nil {
		t.Fatal(err)
	}
	s.started(filepath.Join(dir, "helper.exe"))
	return dir
}

func TestInstallsCodexFromTheOfficialPlace(t *testing.T) {
	p := newPlatform(t, "ok")
	s, d := newTestSetup(t, p.URL)
	o := newOfficial(t, s, "26.2.0.0")
	put(t, s, map[string]string{"config.toml": configText(p.URL, "m"), "auth.json": string(keyFile(secret))})
	s.GetCodex(false)
	st := finish(t, s)
	if st.Step != "done" || d.version != "26.2.0.0" || st.Codex.Installed != "26.2.0.0" || st.Codex.Behind {
		t.Fatalf("%+v", st)
	}
	if o.leaks != 0 {
		t.Error("sent the key to someone else")
	}
	if left, _ := filepath.Glob(filepath.Join(s.data, "download", "*.msix*")); len(left) != 0 {
		t.Errorf("left %v", left)
	}
}

func TestDownloadGoesOnWhereItStopped(t *testing.T) {
	s, d := newTestSetup(t, "http://127.0.0.1:1")
	o := newOfficial(t, s, "26.2.0.0")
	o.cut = 60_000
	s.GetCodex(false)
	if st := finish(t, s); st.Step != "failed" || d.version != "" {
		t.Fatalf("%+v", st)
	}
	s.GetCodex(false)
	if st := finish(t, s); st.Step != "done" || len(o.ranges) != 2 || !strings.HasPrefix(o.ranges[1], "bytes=") || o.ranges[1] == "bytes=0-" {
		t.Fatalf("%+v %q", st, o.ranges)
	}

	// Mostly nobody has to press again.
	d.version, d.provisioned, s.tries, o.cut, o.ranges = "", "", 2, 60_000, nil
	s.GetCodex(false)
	if st := finish(t, s); st.Step != "done" || len(o.ranges) != 2 {
		t.Fatalf("%+v %q", st, o.ranges)
	}
	s.tries = 1

	// A newer file came out in between: start again, never glue two together.
	d.version, d.provisioned = "", ""
	o.cut = 60_000
	s.GetCodex(false)
	finish(t, s)
	o.latest, o.file = "26.3.0.0", codexMsix(t, "26.3.0.0")
	s.GetCodex(false)
	if st := finish(t, s); st.Step != "done" || d.version != "26.3.0.0" {
		t.Fatalf("%+v %q", st, d.version)
	}
}

func TestRefusalKeepsTheDownload(t *testing.T) {
	s, d := newTestSetup(t, "http://127.0.0.1:1")
	o := newOfficial(t, s, "26.2.0.0")
	d.refuse = errors.New("你沒有同意安裝。")
	s.GetCodex(false)
	if st := finish(t, s); st.Step != "failed" || st.Message != "你沒有同意安裝。" {
		t.Fatalf("%+v", st)
	}
	d.refuse = nil
	s.GetCodex(false)
	if st := finish(t, s); st.Step != "done" || o.fetched != 1 {
		t.Fatalf("%+v, fetched %d times", st, o.fetched)
	}
}

func TestUsesTheFileNextToIt(t *testing.T) {
	s, d := newTestSetup(t, "http://127.0.0.1:1")
	o := newOfficial(t, s, "26.9.0.0")
	dir := beside(t, s, "any name.Msix", codexMsix(t, "26.2.0.0"))
	if err := os.WriteFile(filepath.Join(dir, licenseFile), []byte("<License/>"), 0o600); err != nil {
		t.Fatal(err)
	}
	if st := s.State(); st.Codex.Pack == nil || st.Codex.Pack.Version != "26.2.0.0" || st.Codex.Pack.Problem != "" {
		t.Fatalf("%+v", st.Codex)
	}
	d.installing = func() { s.Cleanup(false) }
	s.GetCodex(false)
	if st := finish(t, s); st.Step != "done" || d.version != "26.2.0.0" || o.fetched != 0 {
		t.Fatalf("%+v, fetched %d", st, o.fetched)
	}
	if _, err := os.Stat(filepath.Join(dir, "any name.Msix")); err != nil {
		t.Error("deleted although unticked")
	}

	// The installed one is as new: the file next to it is no longer of use.
	s.CheckCodex()
	s.GetCodex(false)
	if st := finish(t, s); d.version != "26.9.0.0" || o.fetched != 1 {
		t.Fatalf("%+v %q", st, d.version)
	}
}

func TestRefusesFilesThatAreNotCodex(t *testing.T) {
	good := codexMsix(t, "26.2.0.0")
	for name, data := range map[string][]byte{
		"another app":       msix(t, "Evil.App", codexPublisher, "x64", "99.0.0.0", 1),
		"another publisher": msix(t, codexName, "CN=Evil", "x64", "99.0.0.0", 1),
		"another processor": msix(t, codexName, codexPublisher, "arm64", "99.0.0.0", 1),
		"still arriving":    good[:len(good)/2],
		"no package":        []byte("hello"),
	} {
		t.Run(name, func(t *testing.T) {
			s, _ := newTestSetup(t, "http://127.0.0.1:1")
			beside(t, s, "a.msix", data)
			if p := s.State().Codex.Pack; p == nil || p.Problem == "" {
				t.Errorf("%+v", p)
			}
		})
	}
	t.Run("changed after signing", func(t *testing.T) {
		s, d := newTestSetup(t, "http://127.0.0.1:1")
		beside(t, s, "a.msix", good)
		d.unsigned = true
		s.GetCodex(false)
		if st := finish(t, s); st.Step != "failed" || d.version != "" {
			t.Fatalf("%+v", st)
		}
	})
	t.Run("no file at all", func(t *testing.T) {
		s, _ := newTestSetup(t, "http://127.0.0.1:1")
		if p := s.State().Codex.Pack; p != nil {
			t.Errorf("%+v", p)
		}
	})
}

func TestTeacherHasInstalledItForEveryone(t *testing.T) {
	s, d := newTestSetup(t, "http://127.0.0.1:1")
	o := newOfficial(t, s, "26.2.0.0")
	d.provisioned = "26.2.0.0"
	s.GetCodex(false)
	if st := finish(t, s); st.Step != "done" || d.version != "26.2.0.0" || o.fetched != 0 || d.elevated != 0 {
		t.Fatalf("%+v %+v", st, d)
	}
}

func TestUpdateClosesCodexOnlyWhenEverythingIsReady(t *testing.T) {
	s, d := newTestSetup(t, "http://127.0.0.1:1")
	o := newOfficial(t, s, "26.2.0.0")
	d.version, d.running = "26.1.0.0", true
	s.CheckCodex()
	if st := s.State(); !st.Codex.Behind {
		t.Fatalf("%+v", st.Codex)
	}
	o.cut = 60_000
	s.GetCodex(true)
	if finish(t, s); d.closed != 0 {
		t.Fatal("closed Codex for a download that failed")
	}
	s.GetCodex(false)
	if st := finish(t, s); st.Step != "close_codex" || d.version != "26.1.0.0" {
		t.Fatalf("%+v", st)
	}
	s.GetCodex(true)
	if st := finish(t, s); st.Step != "done" || d.version != "26.2.0.0" || d.closed != 1 || d.reopened != 1 {
		t.Fatalf("%+v %+v", st, d)
	}
}

func TestStop(t *testing.T) {
	s, d := newTestSetup(t, "http://127.0.0.1:1")
	o := newOfficial(t, s, "26.2.0.0")
	begun, wait := make(chan bool), make(chan bool)
	defer close(wait)
	rest := o.Config.Handler
	o.Config.Handler = http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if !strings.HasSuffix(r.URL.Path, ".msix") {
			rest.ServeHTTP(w, r)
			return
		}
		w.Header().Set("Content-Length", "1000000")
		_, _ = w.Write(make([]byte, 5000))
		w.(http.Flusher).Flush()
		begun <- true
		<-wait
	})
	s.GetCodex(false)
	<-begun
	s.Stop()
	if st := finish(t, s); st.Step != "ready" || d.version != "" {
		t.Fatalf("%+v", st)
	}
}

// The same file is what the platform's own test has to come up with.
func TestOneFileInstallsAndLeavesTheAccountToThePerson(t *testing.T) {
	made := oneFile(t)
	if program, err := programOnly(made); err != nil || string(program) != "MZ helper" {
		t.Fatalf("%q %v", program, err)
	}
	p := newPlatform(t, "ok")
	s, d := newTestSetup(t, p.URL)
	s.official = "http://127.0.0.1:1/" // no network needed for Codex
	s.started(made)
	s.Begin()
	if st := finish(t, s); st.Step != "done" || d.version != "26.2.0.0" || st.Account != "none" || d.reopened != 0 {
		t.Fatalf("%+v %+v", st, d)
	}
	if left, _ := filepath.Glob(filepath.Join(s.data, "download", "*.msix*")); len(left) != 0 {
		t.Errorf("left %v", left)
	}
	// The big file has done its work; the helper stays, with a shortcut.
	if _, err := os.Stat(made); !os.IsNotExist(err) || !d.installed || !strings.Contains(s.State().Message, "刪除") {
		t.Errorf("%v %+v %q", err, d, s.State().Message)
	}
	// Opened once more: nothing happens by itself, now or when the window is shown.
	again := oneFile(t)
	s.started(again)
	s.Begin()
	s.Begin()
	if finish(t, s); d.elevated != 1 || p.authorized != 0 {
		t.Errorf("%+v, signed in %d times", d, p.authorized)
	}
}

func TestAsksBeforeUpdatingAnOldCodex(t *testing.T) {
	begin := func(t *testing.T, version string) (*Setup, *fakeDesktop) {
		made := oneFile(t) // 26.2.0.0
		p := newPlatform(t, "ok")
		s, d := newTestSetup(t, p.URL)
		s.official = "http://127.0.0.1:1/"
		d.version, d.running = version, true
		s.started(made)
		s.Begin()
		return s, d
	}
	t.Run("yes", func(t *testing.T) {
		s, d := begin(t, "26.1.0.0")
		if st := finish(t, s); st.Step != "ask_update" || d.closed != 0 || d.elevated != 0 {
			t.Fatalf("%+v %+v", st, d)
		}
		s.Continue(true)
		if st := finish(t, s); st.Step != "done" || d.version != "26.2.0.0" || d.closed != 1 || st.Account != "none" || d.reopened != 1 {
			t.Fatalf("%+v %+v", st, d)
		}
	})
	t.Run("no", func(t *testing.T) {
		s, d := begin(t, "26.1.0.0")
		s.Continue(false)
		if st := finish(t, s); st.Step != "ready" || d.version != "26.1.0.0" || st.Account != "none" {
			t.Fatalf("%+v %+v", st, d)
		}
	})
	t.Run("no, and there is an account", func(t *testing.T) {
		s, d := begin(t, "26.1.0.0")
		put(t, s, map[string]string{"auth.json": "mine"})
		s.Continue(false)
		if st := finish(t, s); st.Step != "ready" || d.closed != 0 || st.Account != "own" {
			t.Fatalf("%+v %+v", st, d)
		}
	})
	t.Run("already as new", func(t *testing.T) {
		s, d := begin(t, "26.2.0.0")
		if st := finish(t, s); st.Step == "ask_update" || d.elevated != 0 {
			t.Fatalf("%+v", st)
		}
	})
	t.Run("updated for the whole computer meanwhile", func(t *testing.T) {
		s, d := begin(t, "26.1.0.0")
		d.provisioned = "26.2.0.0"
		s.Continue(true)
		if st := finish(t, s); st.Step != "done" || d.version != "26.2.0.0" || d.elevated != 0 {
			t.Fatalf("%+v %+v", st, d)
		}
	})
}

func TestAnOrdinaryStartDoesNothingByItself(t *testing.T) {
	s, d := newTestSetup(t, "http://127.0.0.1:1")
	s.started(filepath.Join(t.TempDir(), "codex-setup.exe"))
	s.Begin()
	if st := finish(t, s); st.Step != "ready" || d.elevated != 0 {
		t.Fatalf("%+v", st)
	}
}

func TestNeverReplacesAnAccountByItself(t *testing.T) {
	p := newPlatform(t, "ok")
	s, d := newTestSetup(t, p.URL)
	put(t, s, map[string]string{"auth.json": `{"tokens":"mine"}`})
	dir := beside(t, s, "a.msix", codexMsix(t, "26.2.0.0"))
	if err := os.WriteFile(filepath.Join(dir, licenseFile), []byte("<License/>"), 0o600); err != nil {
		t.Fatal(err)
	}
	s.Begin()
	if st := finish(t, s); st.Step != "done" || d.version != "26.2.0.0" || st.Account != "own" || p.authorized != 0 {
		t.Fatalf("%+v", st)
	}
}

func TestSaysOnceWhenUpdatesDoNotArrive(t *testing.T) {
	s, d := newTestSetup(t, "http://127.0.0.1:1")
	newOfficial(t, s, "26.2.0.0")
	now := time.Now()
	s.now = func() time.Time { return now }
	d.version = "26.1.0.0"
	s.CheckCodex()
	now = now.Add(6 * 24 * time.Hour)
	if s.CheckCodex(); len(d.notes) != 0 {
		t.Fatal("too soon: Codex updates itself")
	}
	now = now.Add(25 * time.Hour)
	s.CheckCodex()
	s.CheckCodex()
	if len(d.notes) != 1 {
		t.Fatalf("%q", d.notes)
	}
	// Moving at all means that its own updates work.
	d.version = "26.1.5.0"
	s.CheckCodex()
	now = now.Add(24 * time.Hour)
	if s.CheckCodex(); len(d.notes) != 1 {
		t.Fatalf("%q", d.notes)
	}
}

func TestVersionsAreNumbers(t *testing.T) {
	for _, c := range []struct {
		a, b  string
		older bool
	}{{"26.9.0.0", "26.10.0.0", true}, {"26.10.0.0", "26.9.0.0", false}, {"26.1.0.0", "26.1.0.0", false}, {"26.1.0.0", "", false}, {"", "26.1.0.0", true}} {
		if older(c.a, c.b) != c.older {
			t.Errorf("%+v", c)
		}
	}
}

func oneFile(t *testing.T) string {
	t.Helper()
	b, err := os.ReadFile(filepath.Join("testdata", "onefile.exe"))
	path := filepath.Join(t.TempDir(), "Codex 安裝程式.exe")
	if err = errors.Join(err, os.WriteFile(path, b, 0o600)); err != nil {
		t.Fatal(err)
	}
	return path
}

func TestKeepsTheInstallerUnlessItDidItsWorkHere(t *testing.T) {
	try := func(t *testing.T, file string, prepare func(*Setup, *fakeDesktop)) {
		p := newPlatform(t, "ok")
		s, d := newTestSetup(t, p.URL)
		s.official = "http://127.0.0.1:1/"
		prepare(s, d)
		s.started(file)
		s.Begin()
		finish(t, s)
		s.Continue(false)
		finish(t, s)
		if _, err := os.Stat(file); err != nil {
			t.Error("deleted")
		}
	}
	t.Run("Codex was there already", func(t *testing.T) {
		try(t, oneFile(t), func(_ *Setup, d *fakeDesktop) { d.version = "26.2.0.0" })
	})
	t.Run("not updated", func(t *testing.T) {
		try(t, oneFile(t), func(_ *Setup, d *fakeDesktop) { d.version = "26.1.0.0" })
	})
	t.Run("not installed", func(t *testing.T) {
		try(t, oneFile(t), func(_ *Setup, d *fakeDesktop) { d.refuse = errors.New("no") })
	})
	t.Run("unticked", func(t *testing.T) {
		p := newPlatform(t, "authorization_pending", "ok")
		s, d := newTestSetup(t, p.URL)
		s.official = "http://127.0.0.1:1/"
		d.version = "26.1.0.0"
		file := oneFile(t)
		s.started(file)
		s.Begin()
		if st := s.State(); st.Cleanup == nil || !*st.Cleanup {
			t.Fatal("not ticked at first")
		}
		s.Cleanup(false)
		s.Continue(true)
		if st := finish(t, s); st.Step != "done" || d.version != "26.2.0.0" || st.Cleanup != nil {
			t.Fatalf("%+v", st)
		}
		if _, err := os.Stat(file); err != nil {
			t.Error("deleted")
		}
	})
	t.Run("no other way to open the helper", func(t *testing.T) {
		try(t, oneFile(t), func(_ *Setup, d *fakeDesktop) { d.noShortcut = true })
	})
	t.Run("shared by everyone on this computer", func(t *testing.T) {
		file := oneFile(t)
		t.Setenv("PUBLIC", filepath.Dir(file))
		try(t, file, func(*Setup, *fakeDesktop) {})
	})
	t.Run("a package beside the helper", func(t *testing.T) {
		dir := t.TempDir()
		if err := os.WriteFile(filepath.Join(dir, licenseFile), []byte("x"), 0o600); err != nil {
			t.Fatal(err)
		}
		file := filepath.Join(dir, "codex.msix")
		if err := os.WriteFile(file, codexMsix(t, "26.2.0.0"), 0o600); err != nil {
			t.Fatal(err)
		}
		p := newPlatform(t, "ok")
		s, d := newTestSetup(t, p.URL)
		helper := filepath.Join(dir, "helper.exe")
		if err := os.WriteFile(helper, []byte("MZ"), 0o600); err != nil {
			t.Fatal(err)
		}
		d.version = "26.2.0.0" // as on the computer where the files were prepared
		s.started(helper)
		s.Begin()
		s.Continue(false)
		finish(t, s)
		for _, f := range []string{file, helper} {
			if _, err := os.Stat(f); err != nil {
				t.Error("deleted")
			}
		}
	})
}

func TestSaysHowFarItIs(t *testing.T) {
	p := newPlatform(t, "ok")
	s, d := newTestSetup(t, p.URL)
	s.official = "http://127.0.0.1:1/"
	var seen State
	d.installing = func() { seen = s.State() }
	s.started(oneFile(t))
	s.Begin()
	if st := finish(t, s); st.Step != "done" || len(st.Stages) != 0 {
		t.Fatalf("%+v", st)
	}
	if seen.Step != "installing" || len(seen.Stages) != 3 || seen.Stages[seen.Stage] != "安裝" {
		t.Errorf("%+v", seen)
	}
	if c := seen.Codex; c.Total == 0 || c.Done != c.Total { // from taking the package out
		t.Errorf("%d of %d", c.Done, c.Total)
	}
}

// What a class gets: the helper and the package, put into everyone's downloads.
func TestDeletesTheTwoFilesOfAClassAndNothingElse(t *testing.T) {
	for _, on := range []bool{true, false} {
		dir := t.TempDir()
		write := func(name string, data []byte) {
			if err := os.WriteFile(filepath.Join(dir, name), data, 0o600); err != nil {
				t.Fatal(err)
			}
		}
		write("Codex 小幫手.exe", []byte("MZ"))
		write("ChatGPT-x64.msix", codexMsix(t, "26.2.0.0"))
		write(licenseFile, []byte("<License/>"))
		write("other.msix", []byte("someone else's"))
		write("homework.docx", []byte("mine"))
		p := newPlatform(t, "ok")
		s, d := newTestSetup(t, p.URL)
		s.official = "http://127.0.0.1:1/"
		var ticked bool
		d.installing = func() {
			c := s.State().Cleanup
			ticked = c != nil && *c
			s.Cleanup(on)
		}
		s.started(filepath.Join(dir, "Codex 小幫手.exe"))
		s.Begin()
		if st := finish(t, s); st.Step != "done" || d.version != "26.2.0.0" || !ticked || strings.Contains(st.Message, "刪除") != on {
			t.Fatalf("%v %+v", ticked, st)
		}
		var left []string
		entries, _ := os.ReadDir(dir)
		for _, e := range entries {
			left = append(left, e.Name())
		}
		if want := map[bool]int{true: 2, false: 5}[on]; len(left) != want {
			t.Errorf("ticked %v: %q", on, left)
		}
	}
}

// Windows never says that it is done, but Codex is there: do not wait forever.
func TestNoticesCodexWithoutBeingTold(t *testing.T) {
	for name, there := range map[string]func(*fakeDesktop){
		"someone installed it another way": func(d *fakeDesktop) { d.mu.Lock(); d.version = "26.2.0.0"; d.mu.Unlock() },
		"it only has to be registered":     func(d *fakeDesktop) { d.mu.Lock(); d.provisioned = "26.2.0.0"; d.mu.Unlock() },
	} {
		t.Run(name, func(t *testing.T) {
			s, d := newTestSetup(t, "http://127.0.0.1:1")
			newOfficial(t, s, "26.2.0.0")
			forever := make(chan struct{})
			defer close(forever)
			d.installing = func() { there(d); <-forever }
			s.GetCodex(false)
			if st := finish(t, s); st.Step != "done" || st.Codex.Installed != "26.2.0.0" {
				t.Fatalf("%+v", st)
			}
		})
	}
	t.Run("nothing at all", func(t *testing.T) {
		s, d := newTestSetup(t, "http://127.0.0.1:1")
		newOfficial(t, s, "26.2.0.0")
		forever := make(chan struct{})
		defer close(forever)
		d.installing = func() { <-forever }
		s.GetCodex(false)
		if st := finish(t, s); st.Step != "failed" || !strings.Contains(st.Message, "重新開機") {
			t.Fatalf("%+v", st)
		}
	})
	t.Run("while it is still being downloaded", func(t *testing.T) {
		s, d := newTestSetup(t, "http://127.0.0.1:1")
		stop := make(chan struct{})
		place := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			if !strings.HasSuffix(r.URL.Path, ".msix") {
				_, _ = w.Write([]byte(`{"buildVersion":"26.2.0.0"}`))
				return
			}
			w.Header().Set("Content-Length", "1000")
			_, _ = w.Write([]byte("begin"))
			w.(http.Flusher).Flush()
			d.mu.Lock()
			d.version = "26.2.0.0"
			d.mu.Unlock()
			select {
			case <-stop:
			case <-r.Context().Done():
			}
		}))
		defer place.Close()
		defer close(stop)
		s.official = place.URL + "/"
		s.GetCodex(false)
		if st := finish(t, s); st.Step != "done" || d.elevated != 0 {
			t.Fatalf("%+v", st)
		}
		if left, _ := os.ReadDir(filepath.Join(s.data, "download")); len(left) != 0 {
			t.Errorf("left behind: %v", left)
		}
	})
}

func TestThePersonCanGoOnWhenWindowsDoesNotAnswer(t *testing.T) {
	s, d := newTestSetup(t, "http://127.0.0.1:1")
	s.lookout.limit = time.Minute
	dir := beside(t, s, "ChatGPT-x64.msix", codexMsix(t, "26.2.0.0"))
	newOfficial(t, s, "26.2.0.0")
	forever := make(chan struct{})
	defer close(forever)
	d.installing = func() { <-forever }
	s.GoAhead() // nothing to go on with yet
	s.GetCodex(false)
	for s.State().Step != "installing" {
		time.Sleep(time.Millisecond)
	}
	s.GoAhead()
	if st := finish(t, s); st.Step != "done" || st.Cleanup != nil {
		t.Fatalf("%+v", st)
	}
	if _, err := os.Stat(filepath.Join(dir, "ChatGPT-x64.msix")); err != nil {
		t.Error("deleted while it may be in use")
	}
	if r := s.Report(); !strings.Contains(r, "installing ChatGPT-x64.msix") || !strings.Contains(r, "over:") || !strings.Contains(r, "Windows 1") {
		t.Error(r)
	}
}

// As seen on a real computer: Codex was there, and making the shortcut hung.
func TestAHangingShortcutDoesNotKeepAnyoneWaiting(t *testing.T) {
	s, d := newTestSetup(t, "http://127.0.0.1:1")
	s.lookout.tidy = 50 * time.Millisecond
	newOfficial(t, s, "26.2.0.0")
	dir := beside(t, s, "ChatGPT-x64.msix", codexMsix(t, "26.2.0.0"))
	forever := make(chan struct{})
	defer close(forever)
	d.shortcut = func() { <-forever }
	d.noShortcut = true // once it is let go
	s.Begin()
	if st := finish(t, s); st.Step != "done" || st.Codex.Installed != "26.2.0.0" {
		t.Fatalf("%+v", st)
	}
	if _, err := os.Stat(filepath.Join(dir, "ChatGPT-x64.msix")); err != nil {
		t.Error("deleted without a way back")
	}
}
