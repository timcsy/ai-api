package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"time"
)

// Own is how much of the person's own ChatGPT account has been used, as Codex
// wrote it down on this computer when it was last used. It is read here and
// goes nowhere else.
type Own struct {
	Percent float64 `json:"percent"`
	Resets  int64   `json:"resets"` // 0: starts again with the next use
	Back    bool    `json:"back"`   // it was nearly used up and has started again
}

const nearlyOut = 90

type limits struct {
	at      time.Time
	windows []limit
}

type limit struct {
	Percent float64 `json:"used_percent"`
	Resets  int64   `json:"resets_at"`
}

func (l limits) own(now time.Time) *Own {
	o, before := &Own{}, 0.0
	for _, w := range l.windows {
		switch {
		case w.Resets <= now.Unix():
			before = max(before, w.Percent)
		case w.Percent >= o.Percent:
			o.Percent, o.Resets = w.Percent, w.Resets
		}
	}
	o.Back = before >= nearlyOut && o.Percent < nearlyOut
	return o
}

// lastLimits looks at the end of the records that changed last.
func lastLimits(home string) (last limits) {
	type file struct {
		path string
		at   time.Time
	}
	var files []file
	_ = filepath.WalkDir(filepath.Join(home, "sessions"), func(path string, d fs.DirEntry, err error) error {
		if err == nil && !d.IsDir() && strings.HasSuffix(path, ".jsonl") {
			if info, err := d.Info(); err == nil {
				files = append(files, file{path, info.ModTime()})
			}
		}
		return nil
	})
	slices.SortFunc(files, func(a, b file) int { return b.at.Compare(a.at) })
	for _, f := range files[:min(5, len(files))] {
		if got := limitsIn(f.path); got.at.After(last.at) {
			last = got
		}
	}
	return last
}

func limitsIn(path string) (last limits) {
	f, err := os.Open(path)
	if err != nil {
		return last
	}
	defer f.Close()
	const enough = 2 << 20
	if info, err := f.Stat(); err == nil && info.Size() > enough {
		_, _ = f.Seek(-enough, io.SeekEnd)
	}
	b, _ := io.ReadAll(io.LimitReader(f, 2*enough))
	for line := range bytes.Lines(b) {
		if !bytes.Contains(line, []byte(`"rate_limits":{`)) {
			continue
		}
		var got struct {
			Timestamp time.Time
			Type      string
			Payload   struct {
				Type   string
				Limits *struct {
					ID        string `json:"limit_id"`
					Primary   *limit
					Secondary *limit
				} `json:"rate_limits"`
			}
		}
		if json.Unmarshal(line, &got) != nil || got.Type != "event_msg" || got.Payload.Type != "token_count" {
			continue
		}
		l := got.Payload.Limits
		if l == nil || (l.ID != "" && l.ID != "codex") || (l.Primary == nil && l.Secondary == nil) || got.Timestamp.Before(last.at) {
			continue
		}
		last = limits{at: got.Timestamp}
		for _, w := range []*limit{l.Primary, l.Secondary} {
			if w != nil {
				last.windows = append(last.windows, *w)
			}
		}
	}
	return last
}

// CheckOwn says when it is time to change to the platform, and when the own
// account can be used again. The person decides: changing closes Codex.
func (s *Setup) CheckOwn() {
	last := lastLimits(s.home)
	var own *Own
	if !last.at.IsZero() {
		own = last.own(s.now())
	}
	s.mu.Lock()
	s.state.Own = own
	s.mu.Unlock()
	if own == nil {
		return
	}
	round := time.Unix(own.Resets, 0).UTC().Format("2006-01-02T15")
	switch account := s.account(); {
	case account == "own" && own.Percent >= 100:
		s.once("own-out-"+round, "自己的帳號額度用完了", "點這裡可以換到本平台繼續用。")
	case account == "own" && own.Percent >= nearlyOut:
		s.once("own-low-"+round, "自己的帳號額度快用完了", "點這裡可以換到本平台。")
	case account == "platform" && own.Back && len(s.ownFiles()) > 0:
		s.once("own-back-"+last.at.UTC().Format("2006-01-02T15"), "自己的帳號額度恢復了", "點這裡可以換回自己的帳號。")
	}
}

// UseOwn opens Codex, which asks for a ChatGPT account where there is none.
func (s *Setup) UseOwn() {
	s.run(func(context.Context) (string, error) {
		if s.account() != "none" {
			return "", errors.New("Codex 已經有帳號了。")
		}
		if err := s.desk.OpenCodex(); err != nil {
			return "", err
		}
		return "", next("own_login")
	})
}
