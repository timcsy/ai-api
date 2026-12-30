package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"time"
)

// Two accounts, "platform" and "own": the one not in use waits in its slot.
// It is saved again every time it is left, because ChatGPT renews its sign-in
// while in use and an old copy would stop working.

func (s *Setup) slot(account string) string {
	return filepath.Join(s.home, ".codex-helper", account)
}

func (s *Setup) ours(config []byte) bool { return bytes.Contains(config, []byte(s.base+"/")) }

// account says who Codex talks to now.
func (s *Setup) account() string {
	now, err := read(s.home)
	switch {
	case s.ours(now["config.toml"]):
		return "platform"
	case err == nil && len(now) == 0:
		return "none"
	}
	return "own"
}

// Switch changes to the other account; pressing twice does no harm.
func (s *Setup) Switch(to string, closeIt bool) {
	s.do(closeIt, func() (string, error) {
		here := s.account() == "platform"
		switch {
		case to == "platform" && !here:
			files, err := s.platformFiles()
			if err != nil {
				return "", err
			}
			if err = s.apply("", files); err != nil {
				return "", err
			}
			s.token = ""
			return "已切換，Codex 現在使用本平台。", nil
		case to == "own" && here:
			files := s.ownFiles()
			if err := s.apply("", files); err != nil {
				return "", err
			}
			if len(files) == 0 {
				return "已切換。這台電腦還沒有你自己的帳號，打開 Codex 後請先登入。", nil
			}
			return "已切換，Codex 現在使用你自己的帳號。", nil
		}
		return "Codex 已經在使用這個帳號。", nil
	})
}

// platformFiles are ready to use: the key in them has just been tried.
func (s *Setup) platformFiles() (map[string][]byte, error) {
	files, _ := read(s.slot("platform"))
	known := s.ours(files["config.toml"])
	if key := keyIn(files["auth.json"]); known && key != "" {
		works, err := s.works(key)
		if err != nil {
			return nil, err
		}
		if works {
			return files, nil
		}
	}
	if err := s.signedIn(); err != nil {
		return nil, err
	}
	if !known {
		return s.fresh(), nil
	}
	files["auth.json"] = keyFile(s.token) // everything else stays as the person left it
	return files, nil
}

// ownFiles is the newer of our own copy and the last backup, made by the one-line
// installer, that is not the platform's. Empty if there never was an account.
func (s *Setup) ownFiles() map[string][]byte {
	saved, _ := os.ReadFile(filepath.Join(s.slot("own"), "saved"))
	if at := s.backup(); at > string(saved) {
		files := map[string][]byte{}
		for _, name := range names {
			if b, err := os.ReadFile(filepath.Join(s.home, name+".bak-"+at)); err == nil {
				files[name] = b
			}
		}
		return files
	}
	files, _ := read(s.slot("own"))
	return files
}

func (s *Setup) backup() string {
	entries, _ := os.ReadDir(s.home)
	newest := ""
	for _, e := range entries {
		n, at, ok := strings.Cut(e.Name(), ".bak-")
		if !ok || !slices.Contains(names, n) || at <= newest {
			continue
		}
		config, err := os.ReadFile(filepath.Join(s.home, "config.toml.bak-"+at))
		if (err == nil || errors.Is(err, os.ErrNotExist)) && !s.ours(config) {
			newest = at
		}
	}
	return newest
}

func keyIn(auth []byte) string {
	var a struct {
		Key string `json:"OPENAI_API_KEY"`
	}
	_ = json.Unmarshal(auth, &a)
	return a.Key
}

func read(dir string) (map[string][]byte, error) {
	files := map[string][]byte{}
	for _, name := range names {
		b, err := os.ReadFile(filepath.Join(dir, name))
		if err == nil {
			files[name] = b
		} else if !errors.Is(err, os.ErrNotExist) {
			return files, err
		}
	}
	return files, nil
}

func save(dir string, files map[string][]byte) error {
	if err := os.MkdirAll(dir, 0o700); err != nil {
		return err
	}
	for _, name := range names {
		path := filepath.Join(dir, name)
		if data, ok := files[name]; ok {
			if err := writeFile(path, data); err != nil {
				return err
			}
		} else if err := os.Remove(path); err != nil && !errors.Is(err, os.ErrNotExist) {
			return err
		}
	}
	return writeFile(filepath.Join(dir, "saved"), []byte(time.Now().Format(stamp)))
}

// apply saves whoever is signed in now, then writes the new files; a name left
// out of `files` is removed. On any error all is put back. With a `kind`, the
// current files are also kept as <name>.<kind>-<time>.
func (s *Setup) apply(kind string, files map[string][]byte) error {
	broken := func(what string) error {
		return fmt.Errorf("%s請確認 %s 可以寫入。%s", what, s.home, unchanged)
	}
	if err := os.MkdirAll(s.home, 0o700); err != nil {
		return broken("無法建立 Codex 設定資料夾。")
	}
	if s.desk.CodexRunning() { // opened again while the person was signing in
		if _, err := s.desk.CloseCodex(); err != nil {
			return errors.New("Codex 又打開了，而且關不掉。請自己關閉後再試一次。" + unchanged)
		}
	}
	before, err := read(s.home)
	if err != nil {
		return broken("讀不到原本的設定。")
	}
	if kind != "" {
		if err := s.keep(kind, before); err != nil {
			return broken("無法備份原本的設定。")
		}
	}
	slot := s.slot("own") // "none" is kept there too: going back to it signs out
	if s.account() == "platform" {
		slot = s.slot("platform")
	}
	if err := save(slot, before); err != nil {
		return broken("無法保存目前的帳號。")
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
				return fmt.Errorf("寫入設定時中斷，而且無法自動復原。原本的設定保存在 %s。", slot)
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
