"""Append-only forged memory ledger. Corrections never overwrite historical claims."""
import hashlib
import json
import sqlite3
import time
from pathlib import Path

DDL = '''
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS forged_events (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 namespace TEXT NOT NULL,
 subject TEXT NOT NULL,
 action TEXT NOT NULL CHECK(action IN ('forge','invalidate','correct')),
 claim TEXT NOT NULL,
 target_id INTEGER REFERENCES forged_events(id),
 reason TEXT NOT NULL,
 evidence TEXT NOT NULL,
 reviewer TEXT NOT NULL,
 previous_hash TEXT NOT NULL,
 event_hash TEXT NOT NULL UNIQUE,
 created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS forged_subject ON forged_events(namespace,subject,id);
CREATE INDEX IF NOT EXISTS forged_promotion ON forged_events(reason);
CREATE TRIGGER IF NOT EXISTS forged_no_update BEFORE UPDATE ON forged_events BEGIN SELECT RAISE(ABORT,'forged memories are immutable'); END;
CREATE TRIGGER IF NOT EXISTS forged_no_delete BEFORE DELETE ON forged_events BEGIN SELECT RAISE(ABORT,'forged memories cannot be deleted'); END;
'''

class ActiveMemoryError(ValueError):
    """The subject already has an active memory; it must be invalidated and corrected."""


class ForgedMemoryLedger:
    def __init__(self, path: str | Path):
        self.db = sqlite3.connect(str(path), timeout=15, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA busy_timeout=15000')
        self.db.executescript(DDL)

    def close(self):
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    @staticmethod
    def _hash(event):
        return hashlib.sha256(json.dumps(event,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()

    def _append(self, namespace, subject, action, claim, target_id, reason, evidence, reviewer, existing=None):
        if not namespace.strip() or not subject.strip() or not claim.strip() or not reviewer.strip():
            raise ValueError('namespace, subject, claim and reviewer required')
        self.db.execute('BEGIN IMMEDIATE')
        try:
            # Checked under the write lock, so concurrent writers cannot both append.
            if existing is not None and (found := existing()) is not None:
                self.db.execute('COMMIT')
                return found
            last = self.db.execute('SELECT event_hash FROM forged_events ORDER BY id DESC LIMIT 1').fetchone()
            previous = last['event_hash'] if last else '0'*64
            created = time.time_ns()
            event = dict(namespace=namespace,subject=subject,action=action,claim=claim,target_id=target_id,reason=reason,evidence=evidence,reviewer=reviewer,previous_hash=previous,created_at=created)
            digest = self._hash(event)
            cur = self.db.execute('INSERT INTO forged_events(namespace,subject,action,claim,target_id,reason,evidence,reviewer,previous_hash,event_hash,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)', (namespace,subject,action,claim,target_id,reason,evidence,reviewer,previous,digest,created))
            self.db.execute('COMMIT')
            return cur.lastrowid
        except BaseException:
            self.db.execute('ROLLBACK')
            raise

    def forge(self, namespace, subject, claim, reviewer, evidence='', promotion_digest=None):
        """Append a claim. A repeated promotion_digest returns the original event id."""
        def existing():
            if promotion_digest is not None and (event := self.find_promotion(promotion_digest)):
                return event['id']
            if self.current(namespace,subject) is not None:
                raise ActiveMemoryError('active memory exists; invalidate with evidence before correction')
            return None
        reason = '' if promotion_digest is None else 'promotion:' + promotion_digest
        return self._append(namespace,subject,'forge',claim,None,reason,evidence,reviewer,existing)

    def find_promotion(self, promotion_digest):
        row = self.db.execute("SELECT * FROM forged_events WHERE action='forge' AND reason=?",('promotion:'+promotion_digest,)).fetchone()
        return dict(row) if row else None

    def head_at(self, entries):
        """Chain head after the first `entries` events, or None if the ledger is shorter."""
        if entries == 0:
            return '0'*64
        row = self.db.execute('SELECT event_hash FROM forged_events ORDER BY id LIMIT 1 OFFSET ?',(entries-1,)).fetchone()
        return row['event_hash'] if row else None

    def invalidate(self, target_id, reason, evidence, reviewer):
        if not all(isinstance(x,str) and x.strip() for x in (reason,evidence,reviewer)):
            raise ValueError('invalidation requires reason, evidence and reviewer')
        row = self.db.execute("SELECT * FROM forged_events WHERE id=? AND action IN ('forge','correct')",(target_id,)).fetchone()
        if row is None or self.current(row['namespace'],row['subject'])['id'] != target_id:
            raise ValueError('target must be the current active forged memory')
        return self._append(row['namespace'],row['subject'],'invalidate',row['claim'],target_id,reason,evidence,reviewer)

    def correct(self, invalidation_id, corrected_claim, reviewer):
        row = self.db.execute("SELECT * FROM forged_events WHERE id=? AND action='invalidate'",(invalidation_id,)).fetchone()
        if row is None or self.current(row['namespace'],row['subject']) is not None:
            raise ValueError('valid unresolved invalidation required')
        newer = self.db.execute('SELECT id FROM forged_events WHERE target_id=? AND action=\'correct\'',(invalidation_id,)).fetchone()
        if newer:
            raise ValueError('already corrected')
        return self._append(row['namespace'],row['subject'],'correct',corrected_claim,invalidation_id,'correction of invalidated memory',row['evidence'],reviewer)

    def current(self, namespace, subject):
        rows = self.db.execute('SELECT * FROM forged_events WHERE namespace=? AND subject=? ORDER BY id',(namespace,subject)).fetchall()
        active = None
        for row in rows:
            if row['action'] in ('forge','correct'):
                active = dict(row)
            elif row['action']=='invalidate':
                active = None
        return active

    def verify(self):
        previous = '0'*64
        count = 0
        for row in self.db.execute('SELECT * FROM forged_events ORDER BY id'):
            event = {key:row[key] for key in ('namespace','subject','action','claim','target_id','reason','evidence','reviewer','previous_hash','created_at')}
            if row['previous_hash'] != previous or self._hash(event) != row['event_hash']:
                return {'ok':False,'failed_id':row['id']}
            previous = row['event_hash']
            count += 1
        return {'ok':True,'entries':count,'head':previous}
