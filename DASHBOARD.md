# PoI Live Dashboard

A read-only view of one state directory: ledger activity, signed requests, identities, evaluation scores, observer findings, the learning queue, and anything that needs attention. It refreshes every 5 seconds.

```powershell
npm --prefix polyglot/web ci
npm --prefix polyglot/web run build
python -m pip install -e ".[trust]"
python -m poi_node.dashboard_http --state "$HOME\.poi-private\state" --open
```

Node.js is needed only for the build. Without `--open`, open the link the server prints. Press `R` to refresh and `P` to pause.

## What it checks

A background task re-verifies the ledger hash chain, every applied change and every cited evidence file at least 30 seconds apart. It rests 20 times as long as the last run took, so a large vault is checked less often rather than using more CPU. Between runs the page shows when the last check finished.

A ledger rewritten with a valid hash chain still passes. Only `governance_cli check` with an earlier signed checkpoint detects that.

## Security

- Listens on `127.0.0.1` only and refuses requests for any other host name, which blocks DNS rebinding.
- Each run creates a new access token. It travels in the link's `#fragment`, which browsers do not send to servers, and the page then removes it from the address bar. It is kept in that tab's session storage.
- With `--open`, the link is passed to your browser on its command line, where other programs running as you can read it.
- Databases are opened in SQLite read-only mode. The dashboard cannot sign, approve, apply or recover anything.
- Claim text is shown in full up to 500 characters. Treat the page as sensitive when sharing your screen.
- There is no TLS or user accounts. Do not put it behind a public proxy.

## API

`GET /api/v1/state?days=7|30|90&namespace=NAME` with `Authorization: Bearer TOKEN`. It supports `ETag` and `If-None-Match`. A missing or unreadable database is reported under `sources`, and its section is `null`.

## Development

Start the server with a fixed token, then run Vite, which forwards `/api` to port 8773:

```powershell
$env:POI_DASHBOARD_TOKEN = "dev"
python -m poi_node.dashboard_http --state private-poi-state
npm --prefix polyglot/web run dev   # open http://127.0.0.1:5173/#token=dev
```
