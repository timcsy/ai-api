package main

import (
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"
)

type window struct {
	percent float64
	resets  time.Time
}

// record adds what Codex writes down after each answer.
func record(t *testing.T, s *Setup, name string, at time.Time, windows ...window) {
	t.Helper()
	dir := filepath.Join(s.home, "sessions", "2026", "12", "30")
	if err := os.MkdirAll(dir, 0o700); err != nil {
		t.Fatal(err)
	}
	one := func(i int) string {
		if i >= len(windows) {
			return "null"
		}
		return fmt.Sprintf(`{"used_percent":%g,"window_minutes":300,"resets_at":%d}`, windows[i].percent, windows[i].resets.Unix())
	}
	limits := "null"
	if len(windows) > 0 {
		limits = fmt.Sprintf(`{"limit_id":"codex","primary":%s,"secondary":%s,"plan_type":"plus"}`, one(0), one(1))
	}
	f, err := os.OpenFile(filepath.Join(dir, name), os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o600)
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	_, _ = fmt.Fprintf(f, `{"timestamp":%q,"type":"event_msg","payload":{"type":"token_count","info":null,"rate_limits":%s}}`+"\n", at.UTC().Format(time.RFC3339Nano), limits)
	_, _ = fmt.Fprintf(f, `{"timestamp":%q,"type":"response_item","payload":{"text":"{\"rate_limits\":{\"primary\":{\"used_percent\":1}}}"}}`+"\n", at.UTC().Format(time.RFC3339Nano))
}

func own(t *testing.T) (*Setup, *fakeDesktop, func(time.Duration), time.Time) {
	s, d := newTestSetup(t, "http://127.0.0.1:1")
	begun := time.Now().Truncate(time.Second)
	now := begun
	s.now = func() time.Time { return now }
	put(t, s, mine)
	return s, d, func(by time.Duration) { now = now.Add(by) }, begun
}

func TestReadsTheOwnAccountsLimitFromThisComputer(t *testing.T) {
	s, d, wait, now := own(t)
	s.CheckOwn()
	if s.State().Own != nil {
		t.Fatal("nothing is known yet")
	}
	record(t, s, "rollout-b.jsonl", now.Add(-time.Hour), window{70, now.Add(time.Hour)})
	record(t, s, "rollout-a.jsonl", now, window{20, now.Add(time.Hour)}, window{35, now.Add(48 * time.Hour)})
	record(t, s, "rollout-a.jsonl", now.Add(time.Second)) // an answer from the platform says nothing
	s.CheckOwn()
	if got := s.State().Own; got == nil || got.Percent != 35 || got.Resets != now.Add(48*time.Hour).Unix() || got.Back {
		t.Fatalf("%+v", got)
	}
	wait(49 * time.Hour)
	s.CheckOwn()
	if got := s.State().Own; got == nil || got.Percent != 0 || got.Back || len(d.notes) != 0 {
		t.Fatalf("%+v %q", got, d.notes)
	}
}

func TestTellsWhenTheOwnAccountRunsOutAndWhenItIsBack(t *testing.T) {
	s, d, p := setUp(t, "ok")
	now := time.Now()
	s.now = func() time.Time { return now }
	switchTo(t, s, "own", "own")
	record(t, s, "a.jsonl", now, window{92, now.Add(5 * time.Hour)})
	s.CheckOwn()
	s.CheckOwn()
	record(t, s, "a.jsonl", now.Add(time.Minute), window{100, now.Add(5 * time.Hour)})
	s.CheckOwn()
	s.CheckOwn()
	if len(d.notes) != 2 || !strings.Contains(d.notes[0], "快用完") || !strings.Contains(d.notes[1], "用完了") {
		t.Fatalf("%q", d.notes)
	}
	switchTo(t, s, "platform", "platform")
	if s.CheckOwn(); len(d.notes) != 2 || s.State().Own.Back {
		t.Fatalf("%q", d.notes)
	}
	now = now.Add(6 * time.Hour)
	s.CheckOwn()
	s.CheckOwn()
	if len(d.notes) != 3 || !strings.Contains(d.notes[2], "恢復") || !s.State().Own.Back {
		t.Fatalf("%q %+v", d.notes, s.State().Own)
	}
	_ = p
}

func TestAFreshStartAsksWhichAccount(t *testing.T) {
	made := oneFile(t)
	p := newPlatform(t, "ok")
	s, d := newTestSetup(t, p.URL)
	s.official = "http://127.0.0.1:1/"
	s.started(made)
	s.Begin()
	if st := finish(t, s); st.Step != "done" || st.Account != "none" || p.authorized != 0 || d.reopened != 0 {
		t.Fatalf("%+v %+v", st, d)
	}
	s.UseOwn()
	if st := finish(t, s); st.Step != "own_login" || d.reopened != 1 || p.authorized != 0 {
		t.Fatalf("%+v %+v", st, d)
	}
	s.SetUp(true) // changed their mind: Codex opens by itself when it is ready
	if st := finish(t, s); st.Step != "done" || st.Account != "platform" || d.reopened != 2 {
		t.Fatalf("%+v %+v", st, d)
	}
}

func TestOnlyTheEndOfLongRecordsIsRead(t *testing.T) {
	s, _, _, now := own(t)
	record(t, s, "a.jsonl", now, window{10, now.Add(time.Hour)})
	path := filepath.Join(s.home, "sessions", "2026", "12", "30", "a.jsonl")
	b, _ := os.ReadFile(path)
	long := slices.Concat([]byte(strings.Repeat("x", 3<<20)+"\n"), b)
	if err := os.WriteFile(path, long, 0o600); err != nil {
		t.Fatal(err)
	}
	if s.CheckOwn(); s.State().Own == nil || s.State().Own.Percent != 10 {
		t.Errorf("%+v", s.State().Own)
	}
}
