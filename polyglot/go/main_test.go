package main
import("net/http";"net/http/httptest";"strings";"testing")
func TestHealth(t *testing.T){r:=httptest.NewRecorder();handler(r,httptest.NewRequest("GET","/health",nil));if r.Code!=200||!strings.Contains(r.Body.String(),"read-only"){t.Fatal(r.Code,r.Body.String())}}
