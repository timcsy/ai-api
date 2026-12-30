//go:build !windows

package main

import (
	"errors"
	"fmt"
	"os"
	"path/filepath"
)

// Only Windows is supported; this lets the page be tried anywhere.
type terminal struct{ installed, autostart bool }

func (t *terminal) CodexRunning() bool        { return false }
func (t *terminal) CloseCodex() (bool, error) { return false, nil }
func (t *terminal) OpenCodex() error {
	return errors.New("找不到 Codex 桌面版，請自己打開。")
}
func (t *terminal) OpenURL(url string) error   { fmt.Println(url); return nil }
func (t *terminal) Installed() bool            { return t.installed }
func (t *terminal) Install() error             { t.installed = true; return nil }
func (t *terminal) Uninstall() error           { *t = terminal{}; return nil }
func (t *terminal) Autostart() bool            { return t.autostart }
func (t *terminal) SetAutostart(on bool) error { t.autostart = on; return nil }
func (t *terminal) Notify(title, text string)  { fmt.Println("!", title, text) }

func run(base, home string) {
	s := NewSetup(base, home, filepath.Join(os.TempDir(), "codex-helper"), &terminal{})
	url, err := serve(s)
	if err != nil {
		tell(err.Error())
		os.Exit(1)
	}
	fmt.Println(url)
	s.watch()
}

func tell(message string) { fmt.Fprintln(os.Stderr, message) }
