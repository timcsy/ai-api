package main

import (
	"archive/zip"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"time"
)

// Where Codex keeps its copy of github.com/openai/plugins, and which one it is.
const (
	pluginsDir  = "plugins"
	pluginsList = ".agents/plugins/api_marketplace.json" // for sign-ins with a key
	pluginsMost = 500 << 20
)

// Plugins fills Codex's store where Codex could not do it by itself: without Git it
// often gets only an old copy that has no list for us. A list that Codex fetched is
// never touched; one from here is renewed when `renew` says it is time to ask.
// It is a nicety, so whatever goes wrong is left for the next try.
func (s *Setup) Plugins(renew bool, patience time.Duration, show func(done, total int64)) {
	if !s.list.TryLock() {
		return
	}
	defer s.list.Unlock()
	if s.account() != "platform" {
		return
	}
	tmp, note := filepath.Join(s.home, ".tmp"), filepath.Join(s.data, "plugins.txt")
	have, ask := "", true
	if _, err := os.Stat(filepath.Join(tmp, pluginsDir, pluginsList)); err == nil {
		is, _ := os.ReadFile(filepath.Join(tmp, "plugins.sha"))
		ours, _ := os.ReadFile(note)
		have = strings.TrimSpace(string(is))
		ask = renew && have != "" && have == strings.TrimSpace(string(ours))
	}
	files, _ := read(s.home)
	key := keyIn(files["auth.json"])
	ctx, cancel := context.WithTimeout(context.Background(), patience)
	defer cancel()
	if ask {
		_ = s.putPlugins(ctx, have, key, show)
	}
	_ = s.putNeon(ctx, key, renew)
}

// Store puts the newest lists there whatever is there now, for when plugins are
// missing in Codex. Codex remembers what it has read, so it has to start again.
func (s *Setup) Store(closeIt bool) {
	if s.desk.CodexRunning() && !closeIt {
		s.ask("close_codex")
		return
	}
	s.run(func(ctx context.Context) (string, error) {
		s.list.Lock()
		defer s.list.Unlock()
		if s.account() != "platform" {
			return "", errors.New("使用自己的帳號時，外掛商店由 ChatGPT 提供。")
		}
		reopen := false
		if s.desk.CodexRunning() {
			var err error
			if reopen, err = s.close(); err != nil {
				return "", err
			}
		}
		files, _ := read(s.home)
		key := keyIn(files["auth.json"])
		ctx, cancel := context.WithTimeout(ctx, 5*time.Minute)
		defer cancel()
		err := s.putPlugins(ctx, "", key, s.progress("plugins"))
		_ = s.putNeon(ctx, key, true)
		if reopen {
			_ = s.desk.OpenCodex()
		}
		if err != nil {
			return "", errors.New("沒有拿到外掛清單，請檢查網路後再試一次。")
		}
		return fmt.Sprintf("外掛商店已更新，共 %d 個外掛。請在 Codex 的「外掛程式」搜尋名稱，例如 GitHub。", s.offered()), nil
	})
}

// offered counts what Codex finds in both lists.
func (s *Setup) offered() (n int) {
	for _, path := range []string{filepath.Join(s.home, ".tmp", pluginsDir, pluginsList), filepath.Join(s.agents, "plugins", "marketplace.json")} {
		var list struct{ Plugins []json.RawMessage }
		b, _ := os.ReadFile(path)
		_ = json.Unmarshal(b, &list)
		n += len(list.Plugins)
	}
	return n
}

var errNothingNew = errors.New("nothing newer, or not offered")

func (s *Setup) putPlugins(ctx context.Context, have, key string, show func(done, total int64)) error {
	tmp := filepath.Join(s.home, ".tmp")
	version, err := s.replace(ctx, "plugins", have, key, tmp, pluginsDir, pluginsList, show)
	if err != nil {
		return err
	}
	// With the real version Codex sees that there is nothing to download.
	return errors.Join(
		writeFile(filepath.Join(tmp, "plugins.sha"), []byte(version+"\n")),
		os.MkdirAll(s.data, 0o700),
		writeFile(filepath.Join(s.data, "plugins.txt"), []byte(version)),
	)
}

// replace puts what the platform offers under this name into a folder, whole or not at all.
func (s *Setup) replace(ctx context.Context, what, have, key, parent, name, must string, show func(done, total int64)) (version string, err error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, s.base+"/v1/device/"+what+"?have="+url.QueryEscape(have), nil)
	if err != nil {
		return "", err
	}
	req.Header.Set("Authorization", "Bearer "+key)
	client := *s.client // no redirects, as always with the key
	client.Timeout = 0  // ctx has it
	res, err := client.Do(req)
	if err != nil {
		return "", err
	}
	defer res.Body.Close()
	if res.StatusCode != http.StatusOK {
		return "", errNothingNew
	}
	if err := os.MkdirAll(parent, 0o700); err != nil {
		return "", err
	}
	file, stage, old := filepath.Join(parent, "helper.zip"), filepath.Join(parent, "helper-new"), filepath.Join(parent, "helper-old")
	clean := func() { _ = errors.Join(os.Remove(file), os.RemoveAll(stage), os.RemoveAll(old)) }
	clean()
	defer clean()
	if err := writeFrom(file, &counter{Reader: res.Body, total: res.ContentLength, show: show}); err != nil {
		return "", err
	}
	if version, err = unzip(file, stage); err != nil {
		return "", err
	}
	if _, err := os.Stat(filepath.Join(stage, must)); err != nil || version == "" {
		return "", errors.New("not what was asked for")
	}
	place := filepath.Join(parent, name)
	if err := move(place, old); err != nil && !errors.Is(err, os.ErrNotExist) {
		return "", err // Codex is using it
	}
	if err := move(stage, place); err != nil {
		_ = move(old, place)
		return "", err
	}
	return version, nil
}

// Neon is not in OpenAI's list. Codex also reads a personal list, which may hold
// the person's own plugins: only one entry is added to it, once.
const (
	neonName   = "neon-postgres"
	neonMark   = ".helper" // in the plugin's folder: it is from here, and which version
	neonPolicy = `{"name":"` + neonName + `","source":{"source":"local","path":"./.agents/plugins/` + neonName + `"},` +
		`"policy":{"installation":"AVAILABLE","authentication":"ON_INSTALL"},"category":"Developer Tools"}`
)

func (s *Setup) putNeon(ctx context.Context, key string, renew bool) error {
	parent := filepath.Join(s.agents, "plugins")
	place, list := filepath.Join(parent, neonName), filepath.Join(parent, "marketplace.json")
	have, err := os.ReadFile(filepath.Join(place, neonMark))
	first := err != nil
	if _, err := os.Stat(place); err == nil && (first || !renew) {
		return nil // someone else's, or not yet time to ask
	}
	all := map[string]json.RawMessage{"name": json.RawMessage(`"more-plugins"`), "interface": json.RawMessage(`{"displayName":"更多外掛"}`)}
	var plugins []json.RawMessage
	switch b, err := os.ReadFile(list); {
	case err == nil:
		all = nil
		if err := json.Unmarshal(b, &all); err != nil || all == nil {
			return errors.New("the personal list cannot be read")
		}
		if err := json.Unmarshal(all["plugins"], &plugins); all["plugins"] != nil && err != nil {
			return err
		}
	case !errors.Is(err, os.ErrNotExist):
		return err
	}
	version, err := s.replace(ctx, "neon", string(have), key, parent, neonName, filepath.Join(".codex-plugin", "plugin.json"), nil)
	if err != nil {
		return err
	}
	if err := writeFile(filepath.Join(place, neonMark), []byte(version)); err != nil || !first {
		return err // later on, whoever took it off the list wants it off
	}
	for _, p := range plugins {
		var one struct{ Name string }
		if _ = json.Unmarshal(p, &one); one.Name == neonName {
			return nil
		}
	}
	if all["plugins"], err = json.Marshal(append(plugins, json.RawMessage(neonPolicy))); err != nil {
		return err
	}
	b, err := json.MarshalIndent(all, "", "  ")
	if err != nil {
		return err
	}
	return writeFile(list, b)
}

// move tries for a moment: a virus scanner may still be looking at new files.
func move(from, to string) (err error) {
	for range 10 {
		if err = os.Rename(from, to); err == nil || errors.Is(err, os.ErrNotExist) {
			return err
		}
		time.Sleep(200 * time.Millisecond)
	}
	return err
}

// unzip returns the note in the file: which version it is.
func unzip(file, to string) (string, error) {
	z, err := zip.OpenReader(file)
	if err != nil {
		return "", err
	}
	defer z.Close()
	var total uint64
	for _, f := range z.File {
		total += f.UncompressedSize64
		if !filepath.IsLocal(filepath.FromSlash(f.Name)) || !f.Mode().IsRegular() || total > pluginsMost {
			return "", errors.New("unexpected content")
		}
		path := filepath.Join(to, filepath.FromSlash(f.Name))
		if err := errors.Join(os.MkdirAll(filepath.Dir(path), 0o700), extract(f, path)); err != nil {
			return "", err
		}
	}
	return z.Comment, nil
}

func extract(f *zip.File, path string) error {
	from, err := f.Open()
	if err != nil {
		return err
	}
	defer from.Close()
	to, err := os.OpenFile(path, os.O_CREATE|os.O_WRONLY|os.O_EXCL, 0o600)
	if err != nil {
		return err
	}
	_, err = io.Copy(to, io.LimitReader(from, pluginsMost))
	return errors.Join(err, to.Close())
}
