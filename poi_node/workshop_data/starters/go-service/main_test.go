package main

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
)

func start(t *testing.T) (*httptest.Server, string) {
	t.Helper()
	file := filepath.Join(t.TempDir(), "notes-data.json")
	store, err := OpenStore(file)
	if err != nil {
		t.Fatal(err)
	}
	server := httptest.NewServer(routes(store))
	t.Cleanup(server.Close)
	return server, file
}

func send(t *testing.T, method, address, kind, body string) *http.Response {
	t.Helper()
	request, err := http.NewRequest(method, address, strings.NewReader(body))
	if err != nil {
		t.Fatal(err)
	}
	request.Header.Set("Content-Type", kind)
	answer, err := http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { answer.Body.Close() })
	return answer
}

func TestAddsKeepsAndDeletes(t *testing.T) {
	server, file := start(t)
	answer := send(t, "POST", server.URL+"/api/notes", "application/json", `{"text":"  tea  "}`)
	var note Note
	if err := json.NewDecoder(answer.Body).Decode(&note); err != nil || answer.StatusCode != 201 || note.Text != "tea" {
		t.Fatal(answer.StatusCode, note, err)
	}
	again, err := OpenStore(file)
	if err != nil || len(again.All()) != 1 || again.All()[0].ID != note.ID {
		t.Fatal("the note was not kept", err)
	}
	for _, want := range []int{204, 404} {
		if got := send(t, "DELETE", server.URL+"/api/notes/"+note.ID, "", "").StatusCode; got != want {
			t.Fatalf("delete gave %d, not %d", got, want)
		}
	}
}

func TestLosesNothingWhenManyWriteAtOnce(t *testing.T) {
	server, file := start(t)
	var all sync.WaitGroup
	for range 20 {
		all.Add(1)
		go func() {
			defer all.Done()
			answer, err := http.Post(server.URL+"/api/notes", "application/json", strings.NewReader(`{"text":"x"}`))
			if err != nil {
				t.Error(err)
				return
			}
			answer.Body.Close()
		}()
	}
	all.Wait()
	again, err := OpenStore(file)
	if err != nil || len(again.All()) != 20 {
		t.Fatal(len(again.All()), err)
	}
}

func TestRefusesWrongInput(t *testing.T) {
	server, _ := start(t)
	for _, item := range []struct {
		kind, body string
		want       int
	}{{"application/json", `{"text":" "}`, 400}, {"application/json", `{`, 400}, {"application/json", `{"text":5}`, 400}, {"application/json", `{"text":"` + strings.Repeat("x", 20_000) + `"}`, 413}, {"text/plain", `{"text":"x"}`, 415}} {
		if got := send(t, "POST", server.URL+"/api/notes", item.kind, item.body).StatusCode; got != item.want {
			t.Errorf("%.30s gave %d, not %d", item.body, got, item.want)
		}
	}
}

func TestRefusesAnotherHostName(t *testing.T) {
	server, _ := start(t)
	request, err := http.NewRequest("GET", server.URL+"/api/notes", nil)
	if err != nil {
		t.Fatal(err)
	}
	request.Host = "evil.example:80"
	answer, err := http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	defer answer.Body.Close()
	if answer.StatusCode != 403 {
		t.Fatal(answer.StatusCode)
	}
}

func TestDoesNotReplaceADamagedFile(t *testing.T) {
	file := filepath.Join(t.TempDir(), "notes-data.json")
	if err := os.WriteFile(file, []byte(`[{`), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := OpenStore(file); err == nil {
		t.Fatal("a damaged file was accepted")
	}
}
