//go:build !windows

package main

import (
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"syscall"
	"time"
)

// Only Windows is supported; this lets the page be tried anywhere.
type terminal struct{ installed, autostart bool }

func (t *terminal) CodexRunning() bool        { return false }
func (t *terminal) CloseCodex() (bool, error) { return false, nil }
func (t *terminal) OpenCodex() error {
	return errors.New("找不到 Codex 桌面版，請自己打開。")
}
func (t *terminal) OpenURL(url string) error       { fmt.Println(url); return nil }
func (t *terminal) Installed() bool                { return t.installed }
func (t *terminal) Install() error                 { t.installed = true; return nil }
func (t *terminal) Uninstall() error               { *t = terminal{}; return nil }
func (t *terminal) Leave()                         { time.AfterFunc(5*time.Second, func() { os.Exit(0) }) }
func (t *terminal) Autostart() bool                { return t.autostart }
func (t *terminal) SetAutostart(on bool) error     { t.autostart = on; return nil }
func (t *terminal) Machine() string                { return "x64" }
func (t *terminal) CodexVersion() string           { return "" }
func (t *terminal) RegisterCodex() error           { return errors.ErrUnsupported }
func (t *terminal) Signed(string) error            { return errors.ErrUnsupported }
func (t *terminal) InstallCodex(_, _ string) error { return errors.ErrUnsupported }
func (t *terminal) Report() string                 { return "" }
func (t *terminal) Notify(title, text string)      { fmt.Println("!", title, text) }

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

func full(err error) bool { return errors.Is(err, syscall.ENOSPC) }

func tell(message string) { fmt.Fprintln(os.Stderr, message) }
