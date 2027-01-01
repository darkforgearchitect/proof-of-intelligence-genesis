# Notes service

A JSON service with a page, in Go 1.22 or later, using only the standard library.

```powershell
go run .
go test ./...
go build -o build\notes.exe .
```

Open the address it prints. Notes are kept in `notes-data.json` where you start it; `-file` and `-address` change both. The page is part of the program, so one file is all you copy.

There is no sign-in: the service answers only this computer.
