"""The task board's database. Every value reaches SQL as a parameter."""
import sqlite3
import time

STATES = ('todo', 'doing', 'done')
TITLE = 200  # characters
MOST = 500  # tasks in one answer
SCHEMA = '''
CREATE TABLE IF NOT EXISTS tasks(
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL CHECK(length(title) BETWEEN 1 AND 200),
    state TEXT NOT NULL DEFAULT 'todo' CHECK(state IN ('todo','doing','done')),
    version INTEGER NOT NULL DEFAULT 1,
    created_at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS tasks_by_state ON tasks(state, id);
'''


class Conflict(Exception):
    """Someone else changed the task first."""


class Tasks:
    """One connection, for one thread."""

    def __init__(self, path):
        self.db = sqlite3.connect(path, isolation_level=None, timeout=10)
        self.db.row_factory = sqlite3.Row
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.executescript(SCHEMA)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.db.close()

    def all(self, state=None):
        if state is not None and state not in STATES:
            raise ValueError(f'state must be one of: {", ".join(STATES)}')
        rows = self.db.execute('SELECT * FROM tasks WHERE ? IS NULL OR state=? ORDER BY id DESC LIMIT ?', (state, state, MOST))
        return [dict(row) for row in rows]

    def add(self, title):
        row = self.db.execute('INSERT INTO tasks(title, created_at) VALUES(?, ?) RETURNING *', (_title(title), int(time.time()))).fetchone()
        return dict(row)

    def change(self, number, version, title=None, state=None):
        """Change a task if it still has the version that the caller saw."""
        if title is None and state is None:
            raise ValueError('give a title or a state')
        if state is not None and state not in STATES:
            raise ValueError(f'state must be one of: {", ".join(STATES)}')
        row = self.db.execute('UPDATE tasks SET title=COALESCE(?, title), state=COALESCE(?, state), version=version+1 WHERE id=? AND version=? RETURNING *',
                              (None if title is None else _title(title), state, number, version)).fetchone()
        if row is None:
            self._explain(number)
        return dict(row)

    def remove(self, number, version):
        if self.db.execute('DELETE FROM tasks WHERE id=? AND version=?', (number, version)).rowcount != 1:
            self._explain(number)

    def _explain(self, number):
        if self.db.execute('SELECT 1 FROM tasks WHERE id=?', (number,)).fetchone():
            raise Conflict('the task was changed in the meantime')
        raise KeyError(number)


def _title(title):
    title = ' '.join(title.split()) if isinstance(title, str) else ''
    if not 0 < len(title) <= TITLE:
        raise ValueError(f'a title has 1 to {TITLE} characters')
    return title
