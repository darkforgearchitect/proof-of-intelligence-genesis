// Serves notes on this computer: GET and POST /api/notes, DELETE /api/notes/ID, and the page.
package main

import (
	"context"
	"embed"
	"encoding/json"
	"errors"
	"flag"
	"io/fs"
	"log/slog"
	"mime"
	"net"
	"net/http"
	"os"
	"os/signal"
	"syscall"
	"time"
)

//go:embed public
var public embed.FS

const mostBytes = 10_000

func reply(writer http.ResponseWriter, status int, value any) {
	writer.Header().Set("Content-Type", "application/json")
	writer.WriteHeader(status)
	if err := json.NewEncoder(writer).Encode(value); err != nil {
		slog.Warn("answer not sent", "error", err)
	}
}

func refuse(writer http.ResponseWriter, err error) {
	status, message := http.StatusInternalServerError, "something went wrong here"
	for known, code := range map[error]int{errText: http.StatusBadRequest, errFull: http.StatusConflict, errMissing: http.StatusNotFound} {
		if errors.Is(err, known) {
			status, message = code, err.Error()
		}
	}
	if status == http.StatusInternalServerError {
		slog.Error("request failed", "error", err)
	}
	reply(writer, status, map[string]string{"error": message})
}

func routes(store *Store) http.Handler {
	pages, err := fs.Sub(public, "public")
	if err != nil {
		panic(err) // the folder is part of the program
	}
	mux := http.NewServeMux()
	mux.Handle("GET /", http.FileServerFS(pages))
	mux.HandleFunc("GET /api/notes", func(writer http.ResponseWriter, _ *http.Request) {
		reply(writer, http.StatusOK, map[string][]Note{"notes": store.All()})
	})
	mux.HandleFunc("POST /api/notes", func(writer http.ResponseWriter, request *http.Request) {
		// A page of another site can send a form without asking, but not JSON.
		if kind, _, err := mime.ParseMediaType(request.Header.Get("Content-Type")); err != nil || kind != "application/json" {
			reply(writer, http.StatusUnsupportedMediaType, map[string]string{"error": "send application/json"})
			return
		}
		var given struct {
			Text string `json:"text"`
		}
		if err := json.NewDecoder(http.MaxBytesReader(writer, request.Body, mostBytes)).Decode(&given); err != nil {
			status, message := http.StatusBadRequest, "the body must be a JSON object with text"
			if large := new(http.MaxBytesError); errors.As(err, &large) {
				status, message = http.StatusRequestEntityTooLarge, "the body is too large"
			}
			reply(writer, status, map[string]string{"error": message})
			return
		}
		note, err := store.Add(given.Text)
		if err != nil {
			refuse(writer, err)
			return
		}
		reply(writer, http.StatusCreated, note)
	})
	mux.HandleFunc("DELETE /api/notes/{id}", func(writer http.ResponseWriter, request *http.Request) {
		if err := store.Remove(request.PathValue("id")); err != nil {
			refuse(writer, err)
			return
		}
		writer.WriteHeader(http.StatusNoContent)
	})
	return guard(mux)
}

// guard sets the headers of every answer and refuses other host names, which a hostile page could point at this computer.
func guard(next http.Handler) http.Handler {
	return http.HandlerFunc(func(writer http.ResponseWriter, request *http.Request) {
		began, header := time.Now(), writer.Header()
		header.Set("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
		header.Set("X-Content-Type-Options", "nosniff")
		header.Set("Referrer-Policy", "no-referrer")
		header.Set("Cache-Control", "no-store")
		host, _, err := net.SplitHostPort(request.Host)
		if err != nil || host != "127.0.0.1" && host != "localhost" {
			reply(writer, http.StatusForbidden, map[string]string{"error": "unknown host"})
			return
		}
		next.ServeHTTP(writer, request)
		slog.Info("request", "method", request.Method, "ms", time.Since(began).Milliseconds())
	})
}

func run() error {
	address := flag.String("address", "127.0.0.1:8000", "where to listen; there is no sign-in, so keep it on this computer")
	file := flag.String("file", "notes-data.json", "where notes are kept")
	flag.Parse()
	store, err := OpenStore(*file)
	if err != nil {
		return err
	}
	server := &http.Server{Addr: *address, Handler: routes(store), ReadHeaderTimeout: 10 * time.Second, ReadTimeout: 20 * time.Second, WriteTimeout: 20 * time.Second, IdleTimeout: time.Minute}
	stop, cancel := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer cancel()
	failed := make(chan error, 1)
	go func() { failed <- server.ListenAndServe() }()
	slog.Info("listening", "address", "http://"+*address)
	select {
	case err := <-failed:
		return err
	case <-stop.Done():
		wait, done := context.WithTimeout(context.Background(), 5*time.Second)
		defer done()
		return server.Shutdown(wait)
	}
}

func main() {
	if err := run(); err != nil {
		slog.Error("stopped", "error", err)
		os.Exit(1)
	}
}
