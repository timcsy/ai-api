package main

import (
	"context"
	"encoding/binary"
	"errors"
	"io"
	"os"
	"path/filepath"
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
func unpack(path, dir string) (msix, license string, err error) {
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
		writeFrom(msix, io.NewSectionReader(f, o.program, o.msix)),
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
	source := self
	if !hasPackage(self) {
		if source = filepath.Dir(self); len(packages(source)) == 0 {
			return
		}
	}
	if os.MkdirAll(s.data, 0o700) == nil {
		_ = writeFile(filepath.Join(s.data, "source.txt"), []byte(source))
		_ = writeFile(filepath.Join(s.data, "begin.txt"), nil)
	}
}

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
		s.goOn(true)
	case usable && older(installed, pack.Version):
		s.ask("ask_update")
	case installed != "" && s.account() == "none":
		s.goOn(false)
	}
}

// Continue is the answer to that question.
func (s *Setup) Continue(update bool) {
	if !update && s.account() != "none" {
		s.set("ready", "")
		return
	}
	s.goOn(update)
}

// goOn installs or updates, then signs in where nobody is: it never replaces an account.
func (s *Setup) goOn(install bool) {
	s.run(func(ctx context.Context) (message string, err error) {
		reopen, gone := false, ""
		if install {
			if message, reopen, err = s.getCodex(ctx); err != nil {
				return "", err
			}
			gone = s.discard()
		}
		if s.account() == "none" {
			reopen = true
			if message, err = s.setUp(); err != nil {
				return "", errors.New(err.Error() + gone)
			}
		}
		message += gone
		if err == nil {
			s.Plugins(false, time.Minute)
		}
		if err == nil && reopen {
			_ = s.desk.OpenCodex()
		}
		return message, err
	})
}

// discard deletes the big installer once it has put Codex on this computer, and
// says so. Not from another drive or a folder for everyone: others may need it.
func (s *Setup) discard() string {
	note := filepath.Join(s.data, "source.txt")
	b, _ := os.ReadFile(note)
	file := string(b)
	if !hasPackage(file) || !strings.EqualFold(filepath.VolumeName(file), filepath.VolumeName(s.data)) {
		return ""
	}
	if public := os.Getenv("PUBLIC"); public != "" {
		if in, err := filepath.Rel(public, file); err == nil && filepath.IsLocal(in) {
			return ""
		}
	}
	if s.desk.Install() != nil { // or there would be no way back to the helper
		return ""
	}
	for range 10 { // the program that was opened may still be ending
		if os.Remove(file) == nil {
			_ = os.Remove(note)
			return "下載的安裝檔已自動刪除，之後請從桌面的「Codex 小幫手」打開。"
		}
		time.Sleep(200 * time.Millisecond)
	}
	return ""
}
