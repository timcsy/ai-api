package main

import (
	"errors"
	"os"
	"path/filepath"
	"testing"
)

func switchTo(t *testing.T, s *Setup, to, want string) {
	t.Helper()
	s.Switch(to, true)
	if st := finish(t, s); st.Step != "done" || st.Account != want {
		t.Fatalf("switch to %s: %+v", to, st)
	}
}

func setUp(t *testing.T, polls ...string) (*Setup, *fakeDesktop, *fakePlatform) {
	t.Helper()
	p := newPlatform(t, polls...)
	s, d := newTestSetup(t, p.URL)
	put(t, s, mine)
	s.SetUp(true)
	if st := finish(t, s); st.Step != "done" || st.Account != "platform" {
		t.Fatalf("%+v", st)
	}
	return s, d, p
}

func current(t *testing.T, s *Setup) [2]string {
	t.Helper()
	f := files(t, s)
	return [2]string{f["config.toml"], f["auth.json"]}
}

func TestEachAccountComesBackAsItWasLeft(t *testing.T) {
	s, d, p := setUp(t, "ok")
	own := [2]string{mine["config.toml"], mine["auth.json"]}
	ours := current(t, s)
	d.running = true
	for i := range 3 {
		switchTo(t, s, "own", "own")
		if current(t, s) != own {
			t.Fatalf("round %d: own account changed", i)
		}
		// ChatGPT renews its sign-in while in use; an old copy would no longer work.
		own = [2]string{own[0] + "# edited\n", own[1] + " renewed"}
		put(t, s, map[string]string{"config.toml": own[0], "auth.json": own[1]})
		switchTo(t, s, "platform", "platform")
		if current(t, s) != ours {
			t.Fatalf("round %d: platform account changed", i)
		}
		ours[0] += "[mcp_servers.mine]\n"
		put(t, s, map[string]string{"config.toml": ours[0]})
	}
	if p.authorized != 1 || d.closed != 1 || d.reopened != 1 {
		t.Errorf("signed in %d times, %+v", p.authorized, d)
	}
}

func TestSignsInAgainOnlyWhenThePlatformRefusesTheOldKey(t *testing.T) {
	s, _, p := setUp(t, "ok")
	put(t, s, map[string]string{"config.toml": current(t, s)[0] + "[mcp_servers.mine]\n"})
	kept := current(t, s)
	switchTo(t, s, "own", "own")

	p.models = 503 // trouble, not a refusal
	before := files(t, s)
	s.Switch("platform", true)
	if st := finish(t, s); st.Step != "failed" || p.authorized != 1 || !same(files(t, s), before) {
		t.Fatalf("%+v", st)
	}
	p.models = 200
	p.refuse = 1
	switchTo(t, s, "platform", "platform")
	if p.authorized != 2 || current(t, s) != kept {
		t.Errorf("signed in %d times; own settings on the platform lost", p.authorized)
	}
}

func TestSwitchingWithoutEverHavingSetUpSignsIn(t *testing.T) {
	p := newPlatform(t, "ok")
	s, _ := newTestSetup(t, p.URL)
	put(t, s, mine)
	switchTo(t, s, "platform", "platform")
	if p.authorized != 1 || current(t, s)[0] != configText(p.URL, "azure/gpt-x") {
		t.Error("not set up")
	}
	switchTo(t, s, "own", "own")
	if current(t, s) != [2]string{mine["config.toml"], mine["auth.json"]} {
		t.Error("own account lost")
	}
}

func TestSomeoneWithNoAccountOfTheirOwnGetsAnEmptyOne(t *testing.T) {
	p := newPlatform(t, "ok")
	s, _ := newTestSetup(t, p.URL)
	if a := s.State().Account; a != "none" {
		t.Fatal(a)
	}
	s.SetUp(true)
	if st := finish(t, s); st.OwnSaved {
		t.Error("claims an account that does not exist")
	}
	switchTo(t, s, "own", "none")
	if current(t, s) != [2]string{} {
		t.Error("files left behind")
	}
	switchTo(t, s, "platform", "platform")
	if p.authorized != 1 {
		t.Error("signed in twice")
	}
}

func TestAFailedSwitchLeavesTheAccountAsItWas(t *testing.T) {
	s, _, _ := setUp(t, "ok")
	before := current(t, s)
	s.write = func(path string, data []byte) error {
		if filepath.Base(path) == "auth.json" {
			return errors.New("disk full")
		}
		return writeFile(path, data)
	}
	s.Switch("own", true)
	if st := finish(t, s); st.Step != "failed" || st.Account != "platform" || current(t, s) != before {
		t.Errorf("%+v", st)
	}
}

// The one-line installer and this program are used on the same computers.
func TestUsesTheNewerOfOurCopyAndTheOneLineInstallersBackup(t *testing.T) {
	platform := configText("https://x.example", "")
	s, _ := newTestSetup(t, "https://x.example")
	put(t, s, map[string]string{
		"config.toml": platform, "auth.json": "{}",
		"auth.json.bak-20260101-090000":   "signed in, no config",
		"config.toml.bak-20260202-090000": platform, "auth.json.bak-20260202-090000": "{}",
	})
	if !s.State().OwnSaved {
		t.Fatal("backup not found")
	}
	switchTo(t, s, "own", "own")
	if current(t, s) != [2]string{"", "signed in, no config"} {
		t.Error("wrong backup")
	}
	// Later the installer runs again over a newer sign-in.
	put(t, s, map[string]string{
		"config.toml": platform, "auth.json": "{}", "auth.json.bak-29990101-090000": "newest",
	})
	switchTo(t, s, "own", "own")
	if current(t, s)[1] != "newest" {
		t.Error("older copy used")
	}
}

func TestSavedAccountsAreForTheOwnerOnly(t *testing.T) {
	s, _, _ := setUp(t, "ok")
	info, err := os.Stat(filepath.Join(s.slot("own"), "auth.json"))
	if err != nil {
		t.Fatal(err)
	}
	if os.PathSeparator == '/' && info.Mode().Perm() != 0o600 {
		t.Error(info.Mode())
	}
}
