package main

import (
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"time"
)

const logMost = 200_000

// note writes down what happened, for when something does not work on a computer
// that we cannot see. It stays there unless the person copies it. No keys.
func (s *Setup) note(format string, a ...any) {
	path := filepath.Join(s.data, "log.txt")
	flags := os.O_CREATE | os.O_WRONLY | os.O_APPEND
	if info, err := os.Stat(path); err == nil && info.Size() > logMost {
		flags = os.O_CREATE | os.O_WRONLY | os.O_TRUNC
	}
	if os.MkdirAll(s.data, 0o700) != nil {
		return
	}
	f, err := os.OpenFile(path, flags, 0o600)
	if err != nil {
		return
	}
	defer f.Close()
	line := strings.Join(strings.Fields(fmt.Sprintf(format, a...)), " ")
	_, _ = fmt.Fprintln(f, s.now().Format("01-02 15:04:05"), line)
}

// Report is what the person can copy and send to whoever helps them.
func (s *Setup) Report() string {
	st := s.State()
	b, _ := os.ReadFile(filepath.Join(s.data, "log.txt"))
	lines := strings.Split(strings.TrimSpace(string(b)), "\n")
	text := fmt.Sprintf("Codex helper %d, %s\nstep %q %q, account %s, Codex %q (newest %q), running %v\n%s\n%s\n",
		number(version), s.now().Format(time.DateTime), st.Step, st.Message, st.Account, st.Codex.Installed, st.Codex.Latest, st.Running,
		strings.TrimSpace(s.desk.Report()), strings.Join(lines[max(0, len(lines)-80):], "\n"))
	if user := filepath.Base(filepath.Dir(s.home)); len(user) > 2 {
		text = strings.ReplaceAll(text, user, "(user)")
	}
	return text
}
