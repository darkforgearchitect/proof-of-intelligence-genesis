"""Observer: watches a PoI state directory and lists what a person should look at.

It reads every other database with mode=ro and writes only its own findings, so it cannot change
a memory, approve anything or start work. Checks are fixed rules, not a model's judgement.
"""
from __future__ import annotations
import hashlib
import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from .forged_memory import ACTIVE, ForgedMemoryLedger, connect_read_only
from .persistent_memory import CURRENT
from .regression_supervisor import RegressionSupervisor
from .text_index import search

DAY = 86400
PROPOSAL_SESSION = 'proposal'
LEVELS = ('serious', 'warning', 'info')
SCHEMA = '''
CREATE TABLE IF NOT EXISTS gaps(namespace TEXT NOT NULL, question TEXT NOT NULL, asked INTEGER NOT NULL, last_at INTEGER NOT NULL, PRIMARY KEY(namespace,question));
CREATE TABLE IF NOT EXISTS findings(id INTEGER PRIMARY KEY AUTOINCREMENT, fingerprint TEXT NOT NULL UNIQUE, kind TEXT NOT NULL, level TEXT NOT NULL,
 namespace TEXT NOT NULL, subject TEXT NOT NULL, detail TEXT NOT NULL, action TEXT NOT NULL,
 state TEXT NOT NULL DEFAULT 'open' CHECK(state IN ('open','dismissed','resolved')), reason TEXT NOT NULL DEFAULT '', first_at INTEGER NOT NULL, last_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS scans(id INTEGER PRIMARY KEY CHECK(id=1), at INTEGER NOT NULL);
'''


def _short(text, limit=160):
    return text if len(text) <= limit else text[:limit - 1] + '…'


def _finding(kind, level, namespace, subject, detail, action, *identity):
    """`identity` is what makes this occurrence unique: new facts reopen a dismissed finding."""
    key = json.dumps([kind, namespace, subject, *identity])
    return {'fingerprint': hashlib.sha256(key.encode()).hexdigest(), 'kind': kind, 'level': level, 'namespace': namespace,
            'subject': _short(subject), 'detail': detail, 'action': action}


class Observer:
    def __init__(self, state):
        self.root = Path(state)
        self.db = sqlite3.connect(str(self.root/'observer.db'), isolation_level=None, timeout=15)
        self.db.row_factory = sqlite3.Row
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.executescript(SCHEMA)

    def close(self):
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def record_gap(self, namespace, question):
        """Remember a question that no memory answered."""
        self.db.execute('INSERT INTO gaps VALUES(?,?,1,?) ON CONFLICT DO UPDATE SET asked=asked+1,last_at=excluded.last_at',
                        (namespace, _short(' '.join(question.lower().split()), 300), int(time.time())))

    def scan(self):
        """Run every check once. Findings that no longer apply become resolved."""
        checks = {self._notes: ('differs', 'unreviewed-change', 'contradiction'), self._gaps: ('gap',), self._regressions: ('regression',),
                  self._calibration: ('calibration',), self._proposals: ('proposal',)}
        found, errors, checked = {}, [], []
        for check, kinds in checks.items():
            try:
                results = list(check())
            except (sqlite3.Error, ValueError) as error:
                errors.append(f'{check.__name__[1:]}: {error}')  # keep its earlier findings
                continue
            checked += kinds
            found.update((item['fingerprint'], item) for item in results)
        now, new = int(time.time()), 0
        self.db.execute('BEGIN IMMEDIATE')
        try:
            before = {row['fingerprint']: row['state'] for row in self.db.execute('SELECT fingerprint,state FROM findings')}
            for item in found.values():
                new += before.get(item['fingerprint']) in (None, 'resolved')
                self.db.execute('''INSERT INTO findings(fingerprint,kind,level,namespace,subject,detail,action,first_at,last_at)
                    VALUES(:fingerprint,:kind,:level,:namespace,:subject,:detail,:action,:now,:now)
                    ON CONFLICT(fingerprint) DO UPDATE SET level=excluded.level,detail=excluded.detail,last_at=excluded.last_at,
                    state=CASE state WHEN 'resolved' THEN 'open' ELSE state END''', {**item, 'now': now})
            gone = [row['id'] for row in self.db.execute("SELECT id,fingerprint,kind FROM findings WHERE state='open'")
                    if row['kind'] in checked and row['fingerprint'] not in found]
            self.db.executemany("UPDATE findings SET state='resolved',last_at=? WHERE id=?", [(now, finding) for finding in gone])
            self.db.execute('INSERT INTO scans VALUES(1,?) ON CONFLICT DO UPDATE SET at=excluded.at', (now,))
            self.db.execute('COMMIT')
        except BaseException:
            self.db.execute('ROLLBACK')
            raise
        return {'new': new, 'resolved': len(gone), 'errors': errors}

    def findings(self, namespace=None, limit=50):
        return open_findings(self.db, namespace, limit)

    def dismiss(self, finding_id, reason):
        """Hide a finding until the facts behind it change."""
        if not reason.strip():
            raise ValueError('reason required')
        if self.db.execute("UPDATE findings SET state='dismissed',reason=? WHERE id=? AND state='open'", (reason, finding_id)).rowcount != 1:
            raise KeyError(finding_id)

    def _open(self, name):
        path = self.root/name
        return connect_read_only(path) if path.is_file() else None

    def _notes(self):
        notes = self._open('knowledge.db')
        if notes is None:
            return
        with closing(notes):
            claims = {}
            ledger = self._open('forged.db')
            if ledger is not None:
                with closing(ledger):
                    claims = {(row['namespace'], row['subject']): row for row in ledger.execute(f'SELECT * FROM forged_events t WHERE {ACTIVE}')}
            for note in notes.execute(f"SELECT t.*,(SELECT MAX(version) FROM memories x WHERE x.namespace=t.namespace AND x.subject=t.subject AND x.status='supported') AS reviewed "
                                      f"FROM memories t WHERE {CURRENT} AND t.status!='retracted'"):
                where = (note['namespace'], note['subject'])
                claim = claims.get(where)
                # An older note was already superseded when the claim was signed.
                if claim and claim['claim'] != note['content'] and note['created_at'] >= claim['created_at'] // 10**9:
                    yield _finding('differs', 'warning', *where, f'Note {note["id"]} says: {_short(note["content"])} The long-term claim says: {_short(claim["claim"])}',
                                   'Decide which is right. Request a signed correction, or retract the note.', note['digest'], claim['event_hash'])
                if note['reviewed'] and note['reviewed'] < note['version']:
                    yield _finding('unreviewed-change', 'warning', *where, f'Unreviewed version {note["version"]} follows reviewed version {note["reviewed"]}: {_short(note["content"])}',
                                   'Review the new version.', note['version'])
            for note in notes.execute(f"SELECT t.*,COUNT(*) AS against FROM memories t JOIN evidence e ON e.memory_id=t.id AND e.stance='contradicts' WHERE {CURRENT} AND t.status='supported' GROUP BY t.id"):
                yield _finding('contradiction', 'serious', note['namespace'], note['subject'], f'Marked supported, but {note["against"]} recorded evidence item(s) contradict it: {_short(note["content"])}',
                               'Review the evidence again.', note['id'], note['against'])

    def _gaps(self):
        rows = self.db.execute('SELECT * FROM gaps WHERE asked>1 AND last_at>? ORDER BY asked DESC LIMIT 100', (int(time.time()) - 30 * DAY,)).fetchall()
        if not rows:
            return
        notes = self._open('knowledge.db')
        ledger = ForgedMemoryLedger(self.root/'forged.db', read_only=True) if (self.root/'forged.db').is_file() else None
        try:
            for row in rows:
                if notes and search(notes, 'memories', row['question'], "t.namespace=? AND t.status!='retracted'", (row['namespace'],), 1):
                    continue
                if ledger and ledger.search(row['question'], row['namespace'], 1):
                    continue
                yield _finding('gap', 'info', row['namespace'], row['question'], f'Asked {row["asked"]} times. No memory contains any of its key words.', 'Record what is known, or research it.')
        finally:
            for db in (notes, ledger):
                if db:
                    db.close()

    def _regressions(self):
        if not (self.root/'regressions.db').is_file():
            return
        with RegressionSupervisor(self.root/'regressions.db', read_only=True) as supervisor:
            revisions = {}
            for row in supervisor.db.execute('SELECT agent,domain,revision FROM evaluations WHERE held_out=1 GROUP BY agent,domain,revision ORDER BY MIN(id)'):
                revisions.setdefault((row['agent'], row['domain']), []).append(row['revision'])
            for (agent, domain), names in revisions.items():
                newest = names[-1]
                drops = [(result['delta'], earlier, result['matched_benchmarks']) for earlier in names[-11:-1]
                         if (result := supervisor.compare(agent, domain, earlier, newest))['status'] == 'regression']
                if drops:
                    delta, earlier, matched = min(drops)
                    yield _finding('regression', 'serious', agent, domain, f'{newest} scores {-delta:.3f} lower than {earlier} on {matched} shared held-out benchmarks.',
                                   'Investigate before using the new revision.', newest, earlier)

    def _calibration(self):
        db = self._open('cognition.db')
        if db is None:
            return
        with closing(db):
            for row in db.execute('SELECT namespace,domain,COUNT(*) AS n,AVG((prediction-actual)*(prediction-actual)) AS brier FROM self_assessments GROUP BY namespace,domain HAVING n>=10 AND brier>0.25'):
                yield _finding('calibration', 'warning', row['namespace'], row['domain'], f'Brier score {row["brier"]:.3f} over {row["n"]} predictions. Always answering 50% would score 0.250.',
                               'Do not rely on stated confidence here.')

    def _proposals(self):
        db = self._open('working.db')
        if db is None:
            return
        now = int(time.time())
        with closing(db):
            for row in db.execute('SELECT * FROM working_memories WHERE session_id=? AND promoted_event_id IS NULL AND expires_at>?', (PROPOSAL_SESSION, now)):
                soon = row['expires_at'] - now < DAY
                yield _finding('proposal', 'warning' if soon else 'info', row['namespace'], row['subject'], f'Proposed for long-term memory as working memory {row["id"]}: {_short(row["content"])}',
                               'Expires within a day. Request signatures now or let it lapse.' if soon else 'Check it, then request signatures.', row['id'])


def open_findings(db, namespace=None, limit=50):
    scope, args = ('', ()) if namespace is None else (' AND namespace=?', (namespace,))
    rows = db.execute("SELECT id,kind,level,namespace,subject,detail,action,first_at FROM findings WHERE state='open'" + scope +
                      " ORDER BY CASE level WHEN 'serious' THEN 0 WHEN 'warning' THEN 1 ELSE 2 END,id DESC LIMIT ?", (*args, limit))
    return [dict(row) for row in rows]
