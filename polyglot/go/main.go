package main

import (
 "encoding/json"
 "log"
 "net/http"
 "time"
)

func handler(w http.ResponseWriter, r *http.Request) {
 if r.Method != http.MethodGet { http.Error(w,"method not allowed",http.StatusMethodNotAllowed); return }
 w.Header().Set("Content-Type","application/json")
 _ = json.NewEncoder(w).Encode(map[string]string{"service":"poi-go-health","status":"ready","mode":"read-only"})
}

func main() {
 mux:=http.NewServeMux()
 mux.HandleFunc("/health",handler)
 server:=&http.Server{Addr:"127.0.0.1:8780",Handler:mux,ReadHeaderTimeout:5*time.Second}
 log.Fatal(server.ListenAndServe())
}
