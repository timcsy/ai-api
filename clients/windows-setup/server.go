package main

import (
	"context"
	"crypto/rand"
	_ "embed"
	"encoding/json"
	"errors"
	"net"
	"net/http"
	"sync/atomic"
	"time"
)

//go:embed page.html
var page []byte

// serve shows the page and returns once no page has asked for the state for
// `idle`: people close the tab, nothing should stay behind.
func serve(s *Setup, open func(url string) error, idle time.Duration) error {
	l, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		return err
	}
	host := l.Addr().String()
	root := "/" + rand.Text() + "/" // only the page we open knows this address
	var seen atomic.Int64
	seen.Store(time.Now().UnixNano())

	act := func(do func(bool)) http.HandlerFunc {
		return func(w http.ResponseWriter, r *http.Request) {
			var in struct{ Force bool }
			_ = json.NewDecoder(http.MaxBytesReader(w, r.Body, 1024)).Decode(&in)
			do(in.Force)
			_ = json.NewEncoder(w).Encode(s.State())
		}
	}
	mux := http.NewServeMux()
	mux.HandleFunc("GET "+root+"{$}", func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
		_, _ = w.Write(page)
	})
	mux.HandleFunc("GET "+root+"state", func(w http.ResponseWriter, _ *http.Request) {
		seen.Store(time.Now().UnixNano())
		_ = json.NewEncoder(w).Encode(s.State())
	})
	mux.HandleFunc("POST "+root+"start", act(s.Start))
	mux.HandleFunc("POST "+root+"restore", act(s.Restore))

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
			h.Set("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
			mux.ServeHTTP(w, r)
		}),
	}
	go func() {
		for time.Since(time.Unix(0, seen.Load())) < idle {
			time.Sleep(idle / 10)
		}
		ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		_ = srv.Shutdown(ctx)
	}()
	if err := open("http://" + host + root); err != nil {
		_ = l.Close()
		return err
	}
	if err := srv.Serve(l); !errors.Is(err, http.ErrServerClosed) {
		return err
	}
	return nil
}
