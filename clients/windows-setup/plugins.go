package main

import (
	"archive/zip"
	"context"
	"errors"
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
	have := ""
	if _, err := os.Stat(filepath.Join(tmp, pluginsDir, pluginsList)); err == nil {
		is, _ := os.ReadFile(filepath.Join(tmp, "plugins.sha"))
		ours, _ := os.ReadFile(note)
		have = strings.TrimSpace(string(is))
		if !renew || have == "" || have != strings.TrimSpace(string(ours)) {
			return
		}
	}
	files, _ := read(s.home)
	ctx, cancel := context.WithTimeout(context.Background(), patience)
	defer cancel()
	if version, err := s.putPlugins(ctx, tmp, have, keyIn(files["auth.json"]), show); err == nil && version != "" {
		_ = os.MkdirAll(s.data, 0o700)
		_ = writeFile(note, []byte(version))
	}
}

func (s *Setup) putPlugins(ctx context.Context, tmp, have, key string, show func(done, total int64)) (version string, err error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, s.base+"/v1/device/plugins?have="+url.QueryEscape(have), nil)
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
		return "", nil // nothing newer, or not offered
	}
	if err := os.MkdirAll(tmp, 0o700); err != nil {
		return "", err
	}
	file, stage, old := filepath.Join(tmp, "helper.zip"), filepath.Join(tmp, "helper-new"), filepath.Join(tmp, "helper-old")
	clean := func() { _ = errors.Join(os.Remove(file), os.RemoveAll(stage), os.RemoveAll(old)) }
	clean()
	defer clean()
	if err := writeFrom(file, &counter{Reader: res.Body, total: res.ContentLength, show: show}); err != nil {
		return "", err
	}
	if version, err = unzip(file, stage); err != nil {
		return "", err
	}
	if _, err := os.Stat(filepath.Join(stage, pluginsList)); err != nil || version == "" {
		return "", errors.New("no list inside")
	}
	place := filepath.Join(tmp, pluginsDir)
	if err := move(place, old); err != nil && !errors.Is(err, os.ErrNotExist) {
		return "", err // Codex is using it
	}
	if err := move(stage, place); err != nil {
		_ = move(old, place)
		return "", err
	}
	// With the real version Codex sees that there is nothing to download.
	return version, writeFile(filepath.Join(tmp, "plugins.sha"), []byte(version+"\n"))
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
