package main

import (
	"crypto/rand"
	_ "embed"
	"encoding/json"
	"net"
	"net/http"
	"time"
)

//go:embed page.html
var page []byte

// serve offers the page on this computer only and returns its address.
func serve(s *Setup) (string, error) {
	l, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		return "", err
	}
	host := l.Addr().String()
	root := "/" + rand.Text() + "/" // only the page we open knows this address

	type input struct {
		Close bool
		To    string
		On    bool
	}
	mux := http.NewServeMux()
	mux.HandleFunc("GET "+root+"{$}", func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
		_, _ = w.Write(page)
	})
	mux.HandleFunc("GET "+root+"report", func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Content-Type", "text/plain; charset=utf-8")
		_, _ = w.Write([]byte(s.Report()))
	})
	mux.HandleFunc("GET "+root+"state", func(w http.ResponseWriter, _ *http.Request) {
		_ = json.NewEncoder(w).Encode(s.State())
	})
	for name, act := range map[string]func(input) error{
		"setup":  func(in input) error { s.SetUp(in.Close); return nil },
		"switch": func(in input) error { s.Switch(in.To, in.Close); return nil },
		"login": func(input) error { // where the person usually signs in, not in this window
			if link := s.State().Link; link != "" {
				return s.desk.OpenURL(link)
			}
			return nil
		},
		"download": func(input) error {
			if link := s.State().Newer; link != "" {
				return s.desk.OpenURL(link)
			}
			return nil
		},
		"platform":      func(input) error { return s.desk.OpenURL(s.base + "/dashboard") },
		"codex":         func(input) error { return s.desk.OpenCodex() },
		"get-codex":     func(in input) error { s.GetCodex(in.Close); return nil },
		"store":         func(in input) error { s.Store(in.Close); return nil },
		"go-ahead":      func(input) error { s.GoAhead(); return nil },
		"continue":      func(in input) error { s.Continue(in.On); return nil },
		"cleanup":       func(in input) error { s.Cleanup(in.On); return nil },
		"own":           func(input) error { s.UseOwn(); return nil },
		"stop":          func(input) error { s.Stop(); return nil },
		"refresh":       func(input) error { s.CheckOwn(); s.Refresh(); return nil },
		"install":       func(input) error { return s.desk.Install() },
		"uninstall":     func(in input) error { s.Uninstall(in.On); return nil },
		"ask-uninstall": func(input) error { s.ask("ask_remove"); return nil },
		"keep":          func(input) error { s.Keep(); return nil },
		"apps":          func(input) error { return s.desk.OpenURL("ms-settings:appsfeatures") },
		"autostart":     func(in input) error { return s.desk.SetAutostart(in.On) },
	} {
		mux.HandleFunc("POST "+root+name, func(w http.ResponseWriter, r *http.Request) {
			var in input
			_ = json.NewDecoder(http.MaxBytesReader(w, r.Body, 1024)).Decode(&in)
			out := struct {
				State
				Error string `json:"error"`
			}{}
			if err := act(in); err != nil {
				out.Error = err.Error()
			}
			out.State = s.State()
			_ = json.NewEncoder(w).Encode(out)
		})
	}

	srv := &http.Server{
		ReadHeaderTimeout: 10 * time.Second,
		Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			// Another site in the same browser must not be able to drive this.
			if r.Host != host || (r.Method != http.MethodGet && r.Header.Get("Origin") != "http://"+host) {
				http.Error(w, "forbidden", http.StatusForbidden)
				return
			}
			h := w.Header()
			h.Set("Cache-Control", "no-store")
			h.Set("Referrer-Policy", "no-referrer")
			h.Set("X-Content-Type-Options", "nosniff")
			h.Set("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; img-src data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
			mux.ServeHTTP(w, r)
		}),
	}
	go func() { _ = srv.Serve(l) }()
	return "http://" + host + root, nil
}
