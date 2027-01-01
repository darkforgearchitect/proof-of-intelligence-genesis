# Task board

A small full-stack application: a SQLite database, a JSON service and a page. It needs Python 3.11 or later and nothing else.

```powershell
python service.py
python -m unittest discover -s tests
```

Open the address that the first command prints. Tasks are kept in `tasks.db` in the folder where you start it. To back them up, stop the service and copy that file.

| Route | Does |
|---|---|
| `GET /api/tasks?state=todo` | Lists tasks, newest first, at most 500 |
| `POST /api/tasks` with `title` | Adds one |
| `PATCH /api/tasks/ID` with `version` and `title` or `state` | Changes one. 409 means that someone changed it first |
| `DELETE /api/tasks/ID` with `version` | Deletes one |

There is no sign-in: the service answers only this computer. Any program running on it can use the service.
