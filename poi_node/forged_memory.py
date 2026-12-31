"""Append-only forged memory ledger. Corrections never overwrite historical claims."""
import hashlib
import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from .text_index import ensure_index, search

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

# For rows aliased t: the claim that currently stands for each subject.
ACTIVE = "t.action!='invalidate' AND NOT EXISTS (SELECT 1 FROM forged_events n WHERE n.namespace=t.namespace AND n.subject=t.subject AND n.id>t.id)"


def connect_read_only(path: str | Path):
    """Open an existing database for reading; never creates, migrates or writes it."""
    db = sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True, timeout=5, isolation_level=None)
    db.row_factory = sqlite3.Row
    return db


class LedgerConflict(ValueError):
    """The requested change no longer fits the current state of the ledger."""


class ActiveMemoryError(LedgerConflict):
    """The subject already has an active memory; it must be invalidated and corrected."""


class ForgedMemoryLedger:
    def __init__(self, path: str | Path, read_only: bool=False):
        if read_only:
            self.db = connect_read_only(path)
            return
        self.db = sqlite3.connect(str(path), timeout=15, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA busy_timeout=15000')
        self.db.executescript(DDL)
        ensure_index(self.db, 'forged_events', 'claim')

    def close(self):
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    @staticmethod
    def _hash(event):
        return hashlib.sha256(json.dumps(event,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()

    @contextmanager
    def _locked(self):
        """Hold the write lock, so state checks and the appends they allow are atomic."""
        self.db.execute('BEGIN IMMEDIATE')
        try:
            yield
            self.db.execute('COMMIT')
        except BaseException:
            if self.db.in_transaction:
                self.db.execute('ROLLBACK')
            raise

    def _append(self, namespace, subject, action, claim, target_id, reason, evidence, reviewer):
        """Append one event; the caller holds the write lock."""
        if not namespace.strip() or not subject.strip() or not claim.strip() or not reviewer.strip():
            raise ValueError('namespace, subject, claim and reviewer required')
        last = self.db.execute('SELECT event_hash FROM forged_events ORDER BY id DESC LIMIT 1').fetchone()
        previous = last['event_hash'] if last else '0'*64
        created = time.time_ns()
        event = dict(namespace=namespace,subject=subject,action=action,claim=claim,target_id=target_id,reason=reason,evidence=evidence,reviewer=reviewer,previous_hash=previous,created_at=created)
        digest = self._hash(event)
        return self.db.execute('INSERT INTO forged_events(namespace,subject,action,claim,target_id,reason,evidence,reviewer,previous_hash,event_hash,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)', (namespace,subject,action,claim,target_id,reason,evidence,reviewer,previous,digest,created)).lastrowid

    def forge(self, namespace, subject, claim, reviewer, evidence='', promotion_digest=None):
        """Append a claim. A repeated promotion_digest returns the original event id."""
        with self._locked():
            if promotion_digest is not None and (event := self.find_promotion(promotion_digest)):
                return event['id']
            if self.current(namespace,subject) is not None:
                raise ActiveMemoryError('active memory exists; invalidate with evidence before correction')
            reason = '' if promotion_digest is None else 'promotion:' + promotion_digest
            return self._append(namespace,subject,'forge',claim,None,reason,evidence,reviewer)

    def amend(self, target_id, target_hash, reason, evidence, reviewer, promotion_digest, replacement=None):
        """Invalidate the active memory and, given a replacement, correct it in one transaction.

        Readers never see a half-finished correction. A repeated promotion_digest returns
        the original event id: the correction, or the invalidation if there is no replacement.
        """
        with self._locked():
            if event := self.find_promotion(promotion_digest, 'invalidate' if replacement is None else 'correct'):
                return event['id']
            reason = f'promotion:{promotion_digest} {reason}'
            target = self._active_target(target_id)
            if target['event_hash'] != target_hash:
                raise LedgerConflict('target differs from the approved one')
            event_id = self._append(target['namespace'],target['subject'],'invalidate',target['claim'],target_id,reason,evidence,reviewer)
            if replacement is None:
                return event_id
            return self._append(target['namespace'],target['subject'],'correct',replacement,event_id,reason,evidence,reviewer)

    def find_promotion(self, promotion_digest, action='forge'):
        """Find the event a governed request produced; its reason starts with the digest."""
        key = 'promotion:' + promotion_digest
        # Range scan on the reason index: '!' sorts just after the space that may follow the key.
        row = self.db.execute('SELECT * FROM forged_events WHERE reason>=? AND reason<? AND action=?',(key,key+'!',action)).fetchone()
        return dict(row) if row else None

    def event(self, event_id):
        row = self.db.execute('SELECT * FROM forged_events WHERE id=?',(event_id,)).fetchone()
        return dict(row) if row else None

    def history(self, namespace, subject):
        """Every event for a subject, oldest first, including invalidated claims."""
        return [dict(row) for row in self.db.execute('SELECT * FROM forged_events WHERE namespace=? AND subject=? ORDER BY id',(namespace,subject))]

    def head_at(self, entries):
        """Chain head after the first `entries` events, or None if the ledger is shorter."""
        if entries == 0:
            return '0'*64
        row = self.db.execute('SELECT event_hash FROM forged_events ORDER BY id LIMIT 1 OFFSET ?',(entries-1,)).fetchone()
        return row['event_hash'] if row else None

    def _active_target(self, target_id):
        target = self.event(target_id)
        active = self.current(target['namespace'],target['subject']) if target else None
        if active is None or active['id'] != target_id:
            raise LedgerConflict('target must be the current active forged memory')
        return target

    def invalidate(self, target_id, reason, evidence, reviewer):
        if not all(isinstance(x,str) and x.strip() for x in (reason,evidence,reviewer)):
            raise ValueError('invalidation requires reason, evidence and reviewer')
        with self._locked():
            target = self._active_target(target_id)
            return self._append(target['namespace'],target['subject'],'invalidate',target['claim'],target_id,reason,evidence,reviewer)

    def correct(self, invalidation_id, corrected_claim, reviewer):
        with self._locked():
            row = self.event(invalidation_id)
            # Unresolved means nothing has happened to the subject since this invalidation.
            if row is None or row['action'] != 'invalidate' or self.history(row['namespace'],row['subject'])[-1]['id'] != invalidation_id:
                raise LedgerConflict('valid unresolved invalidation required')
            return self._append(row['namespace'],row['subject'],'correct',corrected_claim,invalidation_id,'correction of invalidated memory',row['evidence'],reviewer)

    def current(self, namespace, subject):
        # Each event settles the subject's state, so only the latest one matters.
        row = self.db.execute('SELECT * FROM forged_events WHERE namespace=? AND subject=? ORDER BY id DESC LIMIT 1',(namespace,subject)).fetchone()
        return dict(row) if row and row['action'] != 'invalidate' else None

    def active(self, namespace):
        """Every claim that currently stands in a namespace, newest first."""
        return [dict(row) for row in self.db.execute(f'SELECT t.* FROM forged_events t WHERE t.namespace=? AND {ACTIVE} ORDER BY t.id DESC', (namespace,))]

    def search(self, question, namespace=None, limit=20):
        """Active claims matching any word of the question, best match first."""
        where, args = ACTIVE, ()
        if namespace is not None:
            where, args = where + ' AND t.namespace=?', (namespace,)
        return search(self.db, 'forged_events', question, where, args, max(1,min(int(limit),100)))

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
