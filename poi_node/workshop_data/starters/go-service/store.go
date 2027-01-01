package main

import (
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io/fs"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"time"
	"unicode/utf8"
)

const mostNotes = 1000

var (
	errText    = errors.New("text must be 1 to 500 characters")
	errFull    = errors.New("there are too many notes")
	errMissing = errors.New("there is no such note")
)

// Note is one saved text.
type Note struct {
	ID   string    `json:"id"`
	Text string    `json:"text"`
	At   time.Time `json:"at"`
}

// Store keeps notes in one JSON file. Each change is written to a new file first, so a crash leaves the old one whole.
type Store struct {
	mutex sync.Mutex
	file  string
	notes []Note
}

// OpenStore reads the file. A damaged file is an error, so that it is never replaced by an empty one.
func OpenStore(file string) (*Store, error) {
	store := &Store{file: file, notes: []Note{}}
	data, err := os.ReadFile(file)
	if errors.Is(err, fs.ErrNotExist) {
		return store, nil
	}
	if err != nil {
		return nil, err
	}
	return store, json.Unmarshal(data, &store.notes)
}

// All returns a copy, newest first.
func (store *Store) All() []Note {
	store.mutex.Lock()
	defer store.mutex.Unlock()
	return append([]Note{}, store.notes...)
}

// Add saves a note.
func (store *Store) Add(text string) (Note, error) {
	text = strings.TrimSpace(text)
	if length := utf8.RuneCountInString(text); length == 0 || length > 500 {
		return Note{}, errText
	}
	id := make([]byte, 16)
	if _, err := rand.Read(id); err != nil {
		return Note{}, err
	}
	note := Note{ID: hex.EncodeToString(id), Text: text, At: time.Now().UTC()}
	store.mutex.Lock()
	defer store.mutex.Unlock()
	if len(store.notes) >= mostNotes {
		return Note{}, errFull
	}
	return note, store.save(append([]Note{note}, store.notes...))
}

// Remove deletes a note.
func (store *Store) Remove(id string) error {
	store.mutex.Lock()
	defer store.mutex.Unlock()
	left := []Note{}
	for _, note := range store.notes {
		if note.ID != id {
			left = append(left, note)
		}
	}
	if len(left) == len(store.notes) {
		return errMissing
	}
	return store.save(left)
}

func (store *Store) save(notes []Note) error {
	data, err := json.Marshal(notes)
	if err != nil {
		return err
	}
	next, err := os.CreateTemp(filepath.Dir(store.file), "notes-*.tmp")
	if err != nil {
		return err
	}
	defer os.Remove(next.Name()) // does nothing once it was renamed
	_, err = next.Write(data)
	if err = errors.Join(err, next.Close()); err != nil { // Windows cannot rename an open file
		return err
	}
	if err = os.Rename(next.Name(), store.file); err == nil {
		store.notes = notes
	}
	return err
}
