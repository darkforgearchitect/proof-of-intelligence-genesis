"""Durable, versioned, evidence-aware memory for PoI Genesis (stdlib only)."""
from __future__ import annotations
import hashlib
import json
import sqlite3
import time
from pathlib import Path
from .text_index import ensure_index, search

SCHEMA = """
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS memories (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 namespace TEXT NOT NULL,
 subject TEXT NOT NULL,
 version INTEGER NOT NULL,
 content TEXT NOT NULL,
 digest TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('unverified','supported','contested','retracted')),
 confidence REAL NOT NULL CHECK(confidence BETWEEN 0 AND 1),
 created_at INTEGER NOT NULL,
 UNIQUE(namespace,subject,version)
);
CREATE TABLE IF NOT EXISTS evidence (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 memory_id INTEGER NOT NULL REFERENCES memories(id),
 source TEXT NOT NULL,
 source_digest TEXT NOT NULL,
 stance TEXT NOT NULL CHECK(stance IN ('supports','contradicts')),
 observed_at INTEGER NOT NULL,
 UNIQUE(memory_id,source,source_digest,stance)
);
CREATE TABLE IF NOT EXISTS reviews (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 memory_id INTEGER NOT NULL REFERENCES memories(id),
 reviewer TEXT NOT NULL,
 decision TEXT NOT NULL CHECK(decision IN ('supported','contested','retracted')),
 rationale TEXT NOT NULL,
 reviewed_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS learning_queue (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 namespace TEXT NOT NULL,
 subject TEXT NOT NULL,
 reason TEXT NOT NULL,
 state TEXT NOT NULL DEFAULT 'pending' CHECK(state IN ('pending','leased','done')),
 lease_until INTEGER,
 attempts INTEGER NOT NULL DEFAULT 0,
 UNIQUE(namespace,subject,reason,state)
);
CREATE INDEX IF NOT EXISTS idx_memory_lookup ON memories(namespace,subject,version DESC);
CREATE INDEX IF NOT EXISTS idx_queue_state ON learning_queue(state,lease_until);
"""

# For rows aliased t: the newest version of each subject, and the newest reviewed version.
CURRENT = 't.version=(SELECT MAX(x.version) FROM memories x WHERE x.namespace=t.namespace AND x.subject=t.subject)'
REVIEWED = "t.version=(SELECT MAX(x.version) FROM memories x WHERE x.namespace=t.namespace AND x.subject=t.subject AND x.status='supported')"

class MemoryStore:
    def __init__(self, path: str | Path):
        self.db = sqlite3.connect(str(path), timeout=15, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute('PRAGMA busy_timeout=15000')
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.executescript(SCHEMA)
        ensure_index(self.db, 'memories', 'content')

    def close(self):
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def remember(self, namespace: str, subject: str, content: str, confidence: float = 0.0) -> dict:
        if not all(isinstance(v, str) and v.strip() for v in (namespace, subject, content)):
            raise ValueError('namespace, subject, and content must be nonempty')
        if not 0 <= confidence <= 1:
            raise ValueError('confidence must be between 0 and 1')
        digest = hashlib.sha256(content.encode('utf-8')).hexdigest()
        self.db.execute('BEGIN IMMEDIATE')
        try:
            row = self.db.execute('SELECT COALESCE(MAX(version),0) AS v FROM memories WHERE namespace=? AND subject=?', (namespace,subject)).fetchone()
            version = row['v'] + 1
            cur = self.db.execute('INSERT INTO memories(namespace,subject,version,content,digest,status,confidence,created_at) VALUES(?,?,?,?,?,?,?,?)', (namespace,subject,version,content,digest,'unverified',confidence,int(time.time())))
            self.db.execute('COMMIT')
            return {'id':cur.lastrowid,'version':version,'digest':digest,'status':'unverified'}
        except BaseException:
            self.db.execute('ROLLBACK')
            raise

    def attach_evidence(self, memory_id: int, source: str, source_content: str, stance: str):
        if stance not in ('supports','contradicts') or not source.strip() or not source_content.strip():
            raise ValueError('invalid evidence')
        digest = hashlib.sha256(source_content.encode('utf-8')).hexdigest()
        self.db.execute('INSERT OR IGNORE INTO evidence(memory_id,source,source_digest,stance,observed_at) VALUES(?,?,?,?,?)', (memory_id,source,digest,stance,int(time.time())))
        return digest

    def review(self, memory_id: int, reviewer: str, decision: str, rationale: str):
        if decision not in ('supported','contested','retracted') or not reviewer.strip() or not rationale.strip():
            raise ValueError('invalid review')
        self.db.execute('BEGIN IMMEDIATE')
        try:
            evidence = self.db.execute('SELECT COUNT(*) AS n FROM evidence WHERE memory_id=?',(memory_id,)).fetchone()['n']
            if decision == 'supported' and evidence == 0:
                raise ValueError('cannot support a claim without recorded evidence')
            cur = self.db.execute('UPDATE memories SET status=? WHERE id=?',(decision,memory_id))
            if cur.rowcount != 1:
                raise KeyError(memory_id)
            self.db.execute('INSERT INTO reviews(memory_id,reviewer,decision,rationale,reviewed_at) VALUES(?,?,?,?,?)',(memory_id,reviewer,decision,rationale,int(time.time())))
            self.db.execute('COMMIT')
        except BaseException:
            self.db.execute('ROLLBACK')
            raise

    def recall(self, namespace: str, query: str = '', limit: int = 20, supported_only: bool = True) -> list[dict]:
        limit = max(1,min(int(limit),100))
        sql = '''SELECT m.* FROM memories m WHERE m.namespace=?
          AND m.version=(SELECT MAX(x.version) FROM memories x WHERE x.namespace=m.namespace AND x.subject=m.subject)
          AND (m.subject LIKE ? ESCAPE '\\' OR m.content LIKE ? ESCAPE '\\')'''
        term = '%' + query.replace('\\','\\\\').replace('%','\\%').replace('_','\\_') + '%'
        args = [namespace,term,term]
        if supported_only:
            sql += " AND m.status='supported'"
        sql += ' ORDER BY m.created_at DESC,m.id DESC LIMIT ?'
        return [dict(r) for r in self.db.execute(sql,(*args,limit)).fetchall()]

    def search(self, namespace: str, question: str, limit: int = 20, supported_only: bool = True) -> list[dict]:
        """Memories matching any word of the question, best match first.

        The newest reviewed version of a subject stays findable after an unreviewed one is added,
        so an unreviewed note cannot hide reviewed knowledge.
        """
        where = 't.namespace=? AND ' + (REVIEWED if supported_only else f'({CURRENT} OR {REVIEWED})')
        return search(self.db, 'memories', question, where, (namespace,), max(1,min(int(limit),100)))

    def current(self, namespace: str) -> list[dict]:
        """The newest version of every subject, plus its newest reviewed version if different."""
        return [dict(row) for row in self.db.execute(f'SELECT t.* FROM memories t WHERE t.namespace=? AND ({CURRENT} OR {REVIEWED}) ORDER BY t.id DESC', (namespace,))]

    def versions(self, namespace: str, subject: str, limit: int) -> list[dict]:
        return [dict(row) for row in self.db.execute('SELECT * FROM memories WHERE namespace=? AND subject=? ORDER BY version DESC LIMIT ?', (namespace, subject, limit))]

    def note(self, namespace: str, memory_id: int) -> dict | None:
        row = self.db.execute('SELECT * FROM memories WHERE id=? AND namespace=?', (memory_id, namespace)).fetchone()
        return dict(row) if row else None

    def queue_learning(self, namespace: str, subject: str, reason: str):
        if not all((namespace.strip(),subject.strip(),reason.strip())):
            raise ValueError('empty task field')
        self.db.execute('INSERT OR IGNORE INTO learning_queue(namespace,subject,reason) VALUES(?,?,?)',(namespace,subject,reason))

    def lease_task(self, lease_seconds: int = 300) -> dict | None:
        if lease_seconds < 1:
            raise ValueError('lease_seconds must be positive')
        now = int(time.time())
        self.db.execute('BEGIN IMMEDIATE')
        try:
            row = self.db.execute("SELECT * FROM learning_queue WHERE state='pending' OR (state='leased' AND lease_until<=?) ORDER BY id LIMIT 1",(now,)).fetchone()
            if row:
                self.db.execute("UPDATE learning_queue SET state='leased',lease_until=?,attempts=attempts+1 WHERE id=?",(now+lease_seconds,row['id']))
            self.db.execute('COMMIT')
            return dict(row) if row else None
        except BaseException:
            self.db.execute('ROLLBACK')
            raise

    def finish_task(self, task_id: int):
        cur = self.db.execute("UPDATE learning_queue SET state='done',lease_until=NULL WHERE id=? AND state='leased'",(task_id,))
        if cur.rowcount != 1:
            raise ValueError('task is not leased')

    def verify(self) -> dict:
        bad = []
        for row in self.db.execute('SELECT id,content,digest FROM memories'):
            if hashlib.sha256(row['content'].encode('utf-8')).hexdigest() != row['digest']:
                bad.append(row['id'])
        return {'ok':not bad,'invalid_memory_ids':bad}
