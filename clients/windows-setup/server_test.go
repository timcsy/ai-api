package main

import (
	"io"
	"net/http"
	"strings"
	"testing"
	"time"
)

func ask(t *testing.T, method, url string, headers map[string]string) (int, string) {
	t.Helper()
	req, err := http.NewRequest(method, url, strings.NewReader("{}"))
	if err != nil {
		t.Fatal(err)
	}
	for k, v := range headers {
		if k == "Host" {
			req.Host = v
			continue
		}
		req.Header.Set(k, v)
	}
	res, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer res.Body.Close()
	b, _ := io.ReadAll(res.Body)
	return res.StatusCode, string(b)
}

func TestWholeFlowThroughThePage(t *testing.T) {
	p := newPlatform(t, "ok")
	s, d := newTestSetup(t, p.URL)
	url, err := serve(s)
	if err != nil {
		t.Fatal(err)
	}
	origin := strings.Join(strings.SplitN(url, "/", 4)[:3], "/")

	if code, body := ask(t, "GET", url, nil); code != 200 || !strings.Contains(body, "Codex 小幫手") {
		t.Fatalf("page: %d", code)
	}
	for name, c := range map[string]struct {
		method, url string
		headers     map[string]string
		want        int
	}{
		"no pass":        {"GET", origin + "/state", nil, 404},
		"other host":     {"GET", url + "state", map[string]string{"Host": "evil.example"}, 403},
		"other origin":   {"POST", url + "setup", map[string]string{"Origin": "https://evil.example"}, 403},
		"missing origin": {"POST", url + "setup", nil, 403},
	} {
		if code, _ := ask(t, c.method, c.url, c.headers); code != c.want {
			t.Errorf("%s: %d", name, code)
		}
	}
	if p.authorized != 0 {
		t.Fatal("a stranger started the setup")
	}
	if code, _ := ask(t, "POST", url+"setup", map[string]string{"Origin": origin}); code != 200 {
		t.Fatalf("start: %d", code)
	}
	for range 100 {
		_, body := ask(t, "GET", url+"state", nil)
		if strings.Contains(body, secret) {
			t.Fatal("the page can see the key")
		}
		if strings.Contains(body, `"step":"done"`) {
			break
		}
		time.Sleep(5 * time.Millisecond)
	}
	if s.State().Step != "done" {
		t.Fatalf("%+v", s.State())
	}
	for _, c := range []struct {
		path string
		ok   func() bool
	}{
		{"install", func() bool { return d.installed }},
		{"codex", func() bool { return d.reopened == 1 }},
		{"uninstall", func() bool { s.work.Wait(); return !d.installed && d.left }},
	} {
		if code, _ := ask(t, "POST", url+c.path, map[string]string{"Origin": origin}); code != 200 || !c.ok() {
			t.Errorf("%s: %d %+v", c.path, code, d)
		}
	}
}
