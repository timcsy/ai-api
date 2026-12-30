package main

import (
	"slices"
	"strings"
	"testing"
)

func TestShowsUseAndTellsEachThingOnce(t *testing.T) {
	s, d, p := setUp(t, "ok")
	p.notices = `[{"id":"used-80","title":"80%","text":"x"}]`
	for range 3 {
		s.Refresh()
	}
	if st := s.State(); !strings.Contains(string(st.Usage), "本月已用") || st.UsageError != "" {
		t.Fatalf("%+v", st)
	}
	again := NewSetup(s.base, s.home, s.data, d) // after a restart
	again.Refresh()
	p.notices = `[{"id":"used-80","title":"80%","text":"x"},{"id":"used-100","title":"100%","text":"x"}]`
	again.Refresh()
	if !slices.Equal(d.notes, []string{"80%", "100%"}) {
		t.Errorf("%q", d.notes)
	}
}

func TestOnOnesOwnAccountUseIsShownButNothingPopsUp(t *testing.T) {
	s, d, p := setUp(t, "ok")
	switchTo(t, s, "own", "own")
	p.notices = `[{"id":"used-80","title":"80%","text":"x"}]`
	s.Refresh()
	if s.State().Usage == nil || len(d.notes) != 0 {
		t.Errorf("%q", d.notes)
	}
	switchTo(t, s, "platform", "platform")
	s.Refresh()
	if len(d.notes) != 1 {
		t.Error("the notice was lost")
	}
}

func TestSaysOnceThatTheSignInEnded(t *testing.T) {
	s, d, p := setUp(t, "ok")
	p.refuse = 2
	s.Refresh()
	s.Refresh()
	if s.State().UsageError != "signed_out" || len(d.notes) != 1 {
		t.Errorf("%+v %q", s.State(), d.notes)
	}
}

func TestKeepsTheLastNumbersWhileOffline(t *testing.T) {
	s, d, p := setUp(t, "ok")
	s.Refresh()
	p.Close()
	s.Refresh()
	if st := s.State(); st.Usage == nil || st.UsageError != "offline" || len(d.notes) != 0 {
		t.Errorf("%+v", st)
	}
}

func TestNoKeyNoQuestion(t *testing.T) {
	p := newPlatform(t, "ok")
	s, _ := newTestSetup(t, p.URL)
	put(t, s, mine) // someone else's sign-in must never be sent to the platform
	s.Refresh()
	if p.asked != 0 || s.State().UsageError != "" {
		t.Errorf("asked %d", p.asked)
	}
}

func TestOffersANewerProgram(t *testing.T) {
	p := newPlatform(t, "ok")
	s, _ := newTestSetup(t, p.URL)
	p.latest = number(version) + 1
	s.CheckNewer()
	if got := s.State().Newer; got != p.URL+"/install/codex-setup.exe" {
		t.Errorf("%q", got)
	}
	p.latest = number(version)
	s.CheckNewer()
	if got := s.State().Newer; got != "" {
		t.Errorf("%q", got)
	}
}
