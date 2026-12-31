package main

import (
	"context"
	"encoding/binary"
	"errors"
	"io"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"time"
)

// One file for many computers: this program, followed by OpenAI's package and its
// licence byte for byte, their lengths, and a mark. Windows ignores what follows
// a program, and the package keeps its own signature. The platform makes it
// (src/ai_api/services/codex_package.py).
const (
	onefileMark = "AI-API CODEX 1.0"
	tailSize    = 8 + 8 + int64(len(onefileMark))
)

type onefile struct{ program, msix, license int64 }

func readOnefile(f io.ReaderAt, size int64) (o onefile, ok bool) {
	tail := make([]byte, tailSize)
	if size < tailSize {
		return o, false
	}
	if _, err := f.ReadAt(tail, size-tailSize); err != nil || string(tail[16:]) != onefileMark {
		return o, false
	}
	o.msix, o.license = int64(binary.LittleEndian.Uint64(tail)), int64(binary.LittleEndian.Uint64(tail[8:]))
	if o.msix <= 0 || o.license <= 0 || o.msix > size || o.license > size {
		return o, false
	}
	o.program = size - tailSize - o.msix - o.license
	return o, o.program > 0
}

func hasPackage(path string) bool {
	f, err := os.Open(path)
	if err != nil {
		return false
	}
	defer f.Close()
	info, err := f.Stat()
	if err != nil {
		return false
	}
	_, ok := readOnefile(f, info.Size())
	return ok
}

// programOnly is a program without the package that may follow it.
func programOnly(path string) ([]byte, error) {
	f, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	info, err := f.Stat()
	if err != nil {
		return nil, err
	}
	n := info.Size()
	if o, ok := readOnefile(f, n); ok {
		n = o.program
	}
	return io.ReadAll(io.NewSectionReader(f, 0, n))
}

// unpack puts the package and its licence into a folder.
func unpack(path, dir string, show func(done, total int64)) (msix, license string, err error) {
	f, err := os.Open(path)
	if err != nil {
		return "", "", err
	}
	defer f.Close()
	info, err := f.Stat()
	if err != nil {
		return "", "", err
	}
	o, ok := readOnefile(f, info.Size())
	if !ok {
		return "", "", errors.New("no package inside")
	}
	msix, license = filepath.Join(dir, "inside.msix"), filepath.Join(dir, licenseFile)
	return msix, license, errors.Join(
		os.MkdirAll(dir, 0o700),
		writeFrom(msix, &counter{Reader: io.NewSectionReader(f, o.program, o.msix), total: o.msix, show: show}),
		writeFrom(license, io.NewSectionReader(f, o.program+o.msix, o.license)),
	)
}

// writeFrom leaves the whole file or none.
func writeFrom(path string, parts ...io.Reader) error {
	f, err := os.Create(path + ".part")
	if err != nil {
		return err
	}
	_, err = io.Copy(f, io.MultiReader(parts...))
	if err = errors.Join(err, f.Close()); err == nil {
		err = os.Rename(f.Name(), path)
	}
	if err != nil {
		_ = os.Remove(f.Name())
	}
	return err
}

// started notes what this copy was started for. It is written down because a copy
// already in the corner may be the one that does it.
func (s *Setup) started(self string) {
	source, opened := self, ""
	if !hasPackage(self) {
		if source = filepath.Dir(self); len(packages(source)) == 0 {
			return
		}
		opened = self
	}
	if os.MkdirAll(s.data, 0o700) == nil {
		_ = writeFile(filepath.Join(s.data, "source.txt"), []byte(source))
		_ = writeFile(filepath.Join(s.data, "opened.txt"), []byte(opened))
		_ = writeFile(filepath.Join(s.data, "begin.txt"), nil)
	}
}

var installing = []string{"取得安裝檔", "檢查", "安裝"}

// Begin does, once, what the file that was opened is for: nobody has to look for
// a button. Only an old Codex is not touched without asking, as that closes it.
func (s *Setup) Begin() {
	if os.Remove(filepath.Join(s.data, "begin.txt")) != nil {
		return
	}
	pack, installed := s.codex().Pack, s.desk.CodexVersion()
	usable := pack != nil && pack.Problem == ""
	switch {
	case installed == "" && usable:
		s.goOn()
	case usable && older(installed, pack.Version):
		s.offerCleanup()
		s.ask("ask_update")
	}
}

// Continue is the answer to that question.
func (s *Setup) Continue(update bool) {
	if update {
		s.goOn()
		return
	}
	s.mu.Lock()
	s.state.Cleanup = nil
	s.mu.Unlock()
	s.set("ready", "")
}

// goOn installs or updates. Where there is no account yet, the page then asks
// which one it shall be.
func (s *Setup) goOn() {
	s.offerCleanup()
	s.run(func(ctx context.Context) (string, error) {
		s.stages(installing...)
		message, reopen, err := s.getCodex(ctx)
		if err != nil {
			return "", err
		}
		message += s.discard() // last, so that there is time to say no
		s.Plugins(false, time.Minute, s.progress("plugins"))
		if reopen {
			_ = s.desk.OpenCodex()
		}
		return message, nil
	})
}

// deletable are the files that were only there to install Codex: the big installer
// that was opened, or the helper and the package next to it. Not from another
// drive or a folder for everyone: others may need them.
func (s *Setup) deletable() []string {
	b, _ := os.ReadFile(filepath.Join(s.data, "source.txt"))
	source := string(b)
	if source == "" || !strings.EqualFold(filepath.VolumeName(source), filepath.VolumeName(s.data)) {
		return nil
	}
	if public := os.Getenv("PUBLIC"); public != "" {
		if in, err := filepath.Rel(public, source); err == nil && filepath.IsLocal(in) {
			return nil
		}
	}
	if hasPackage(source) {
		return []string{source}
	}
	pack := s.best(source, s.desk.Machine())
	if pack == nil || pack.Problem != "" {
		return nil
	}
	files := []string{pack.path}
	opened, _ := os.ReadFile(filepath.Join(s.data, "opened.txt"))
	for _, path := range []string{filepath.Join(source, licenseFile), string(opened)} {
		if info, err := os.Stat(path); err == nil && info.Mode().IsRegular() && filepath.Dir(path) == source {
			files = append(files, path)
		}
	}
	return files
}

// offerCleanup puts the tick there, unless the person has already answered.
func (s *Setup) offerCleanup() {
	may, yes := len(s.deletable()) > 0, true
	s.mu.Lock()
	defer s.mu.Unlock()
	if !may {
		s.state.Cleanup = nil
	} else if s.state.Cleanup == nil {
		s.state.Cleanup = &yes
	}
}

// Cleanup is the person's answer; it counts until the very end.
func (s *Setup) Cleanup(on bool) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.state.Cleanup != nil {
		s.state.Cleanup = &on
	}
}

// discard deletes the installer if that is wanted, and says so. Codex is there by
// now, so nothing in here may keep the person waiting.
func (s *Setup) discard() string {
	said := make(chan string, 1)
	go func() { said <- s.tidy() }()
	select {
	case message := <-said:
		return message
	case <-time.After(s.lookout.tidy):
		s.note("deleting takes too long, going on")
		return ""
	}
}

func (s *Setup) tidy() string {
	s.mu.Lock()
	wanted := s.state.Cleanup != nil && *s.state.Cleanup
	s.state.Cleanup = nil
	s.mu.Unlock()
	files := s.deletable()
	if !wanted || len(files) == 0 {
		return ""
	}
	s.note("making the shortcuts")
	if err := s.desk.Install(); err != nil { // without one there is no way back here
		s.note("no shortcuts: %v", err)
		return ""
	}
	s.note("deleting %d files", len(files))
	for range 10 { // the program that was opened may still be ending
		files = slices.DeleteFunc(files, func(path string) bool {
			err := os.Remove(path)
			return err == nil || errors.Is(err, os.ErrNotExist)
		})
		if len(files) == 0 {
			_ = os.Remove(filepath.Join(s.data, "source.txt"))
			return "下載的安裝檔已刪除，之後請從桌面的「Codex 小幫手」打開。"
		}
		time.Sleep(200 * time.Millisecond)
	}
	return ""
}
