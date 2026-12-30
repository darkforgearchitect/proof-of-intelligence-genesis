"""Dual-tier PoI memory: expiring working context and durable forged knowledge."""
from __future__ import annotations
import hashlib
import json
import sqlite3
import time
from pathlib import Path
from .forged_memory import ForgedMemoryLedger

DDL = '''
CREATE TABLE IF NOT EXISTS working_memories (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 namespace TEXT NOT NULL,
 session_id TEXT NOT NULL,
 subject TEXT NOT NULL,
 content TEXT NOT NULL,
 created_at INTEGER NOT NULL,
 expires_at INTEGER NOT NULL,
 promoted_event_id INTEGER,
 CHECK(expires_at>created_at)
);
CREATE INDEX IF NOT EXISTS working_active ON working_memories(namespace,session_id,expires_at);
'''

class DualMemory:
    def __init__(self, working_db: str | Path, permanent_db: str | Path):
        self.working = sqlite3.connect(str(working_db),isolation_level=None,timeout=15)
        self.working.row_factory=sqlite3.Row
        self.working.execute('PRAGMA journal_mode=WAL')
        self.working.executescript(DDL)
        self.permanent=ForgedMemoryLedger(permanent_db)

    def close(self):
        self.working.close()
        self.permanent.close()

    def __enter__(self):
        return self

    def __exit__(self,*_):
        self.close()

    def remember_short(self, namespace: str, session_id: str, subject: str, content: str, ttl_seconds: int=3600) -> int:
        if not all(isinstance(x,str) and x.strip() for x in (namespace,session_id,subject,content)):
            raise ValueError('all memory fields must be nonempty')
        if not 1<=ttl_seconds<=604800:
            raise ValueError('TTL must be between 1 second and 7 days')
        now=int(time.time())
        return self.working.execute('INSERT INTO working_memories(namespace,session_id,subject,content,created_at,expires_at) VALUES(?,?,?,?,?,?)',(namespace,session_id,subject,content,now,now+ttl_seconds)).lastrowid

    def recall_short(self, namespace: str, session_id: str, limit: int=20):
        return [dict(r) for r in self.working.execute('SELECT * FROM working_memories WHERE namespace=? AND session_id=? AND expires_at>? ORDER BY id DESC LIMIT ?', (namespace,session_id,int(time.time()),max(1,min(int(limit),100))))]

    def consolidate(self, memory_id: int, reviewer: str, evidence_ref: str, approved: bool=False) -> int:
        """Owner-reviewed promotion; append to permanent ledger, never overwrite it."""
        if approved is not True:
            raise PermissionError('explicit approval required for long-term consolidation')
        if not reviewer.strip() or not evidence_ref.strip():
            raise ValueError('reviewer and evidence reference required')
        row=self.working.execute('SELECT * FROM working_memories WHERE id=?',(memory_id,)).fetchone()
        if row is None or row['expires_at']<=int(time.time()):
            raise ValueError('working memory missing or expired')
        if row['promoted_event_id'] is not None:
            return row['promoted_event_id']
        # The two databases cannot commit together. Keying the forged event to this working
        # memory makes a retry after a crash between the writes return the same event.
        key=json.dumps(['local-consolidation',*(row[k] for k in ('id','namespace','session_id','subject','content','created_at'))],ensure_ascii=False)
        event_id=self.permanent.forge(row['namespace'],row['subject'],row['content'],reviewer,evidence_ref,hashlib.sha256(key.encode()).hexdigest())
        self.mark_promoted(memory_id,row['namespace'],row['subject'],event_id)
        return event_id

    def working_memory(self, memory_id: int):
        """Return one unexpired working memory, or None."""
        row=self.working.execute('SELECT * FROM working_memories WHERE id=? AND expires_at>?',(memory_id,int(time.time()))).fetchone()
        return dict(row) if row else None

    def mark_promoted(self, memory_id: int, namespace: str, subject: str, event_id: int):
        self.working.execute('UPDATE working_memories SET promoted_event_id=? WHERE id=? AND namespace=? AND subject=?',(event_id,memory_id,namespace,subject))

    def recall_long(self, namespace: str, subject: str):
        return self.permanent.current(namespace,subject)

    def search_long(self, question: str, namespace: str | None=None, limit: int=20):
        return self.permanent.search(question,namespace,limit)

    def expire_short(self):
        return self.working.execute('DELETE FROM working_memories WHERE expires_at<=?',(int(time.time()),)).rowcount

    def verify_long(self):
        return self.permanent.verify()
