package main

import (
	"context"
	"errors"
	"net/http"
	"os"
	"path/filepath"
)

var errRemoved = errors.New("removed") // the work is done and so is the program

// Uninstall takes this program off the computer. Codex and what was said in it
// stay; its account stays too, unless the person wants this computer signed out.
func (s *Setup) Uninstall(signOut bool) {
	s.run(func(context.Context) (string, error) {
		message := ""
		if signOut {
			var err error
			if message, err = s.signOut(); err != nil {
				return "", err
			}
		}
		if err := s.desk.Uninstall(); err != nil {
			return "", err
		}
		_ = os.RemoveAll(s.data) // downloads and notes of our own
		s.desk.Leave()
		return message, errRemoved
	})
}

// Keep is the answer "no" to the question whether to uninstall.
func (s *Setup) Keep() { s.ask("ready") }

// signOut gives Codex its own account back and makes the platform's key useless,
// also where an older backup still holds it.
func (s *Setup) signOut() (string, error) {
	account := s.account()
	from := s.slot("platform")
	if account == "platform" {
		from = s.home
	}
	files, _ := read(from)
	reopen := false
	if account == "platform" {
		if s.desk.CodexRunning() {
			var err error
			if reopen, err = s.close(); err != nil {
				return "", err
			}
		}
		if err := s.apply("", s.ownFiles()); err != nil {
			return "", err
		}
	}
	kept := s.slot("platform")
	if account != "none" { // then the own account is the one in use, not the copy
		kept = filepath.Dir(kept)
	}
	_ = os.RemoveAll(kept)
	s.token = ""
	if reopen {
		_ = s.desk.OpenCodex()
	}
	if key := keyIn(files["auth.json"]); key != "" && s.ours(files["config.toml"]) {
		status, err := s.call(http.MethodDelete, "/v1/device", key, nil, nil)
		if err != nil || (status != http.StatusNoContent && status != http.StatusUnauthorized) {
			return "這台電腦已登出，但沒有聯絡上平台。為了安全，請到平台的「我的應用金鑰」移除這台電腦。", nil
		}
	}
	return "這台電腦已登出本平台。", nil
}
