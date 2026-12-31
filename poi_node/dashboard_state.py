"""Read-only view of a PoI state directory for the dashboard.

Every database is opened with SQLite's mode=ro, so viewing can neither create, migrate nor
change anything. A missing or unreadable database is reported and the rest still loads.
"""
from __future__ import annotations
import json
import sqlite3
import threading
import time
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
from .forged_memory import ForgedMemoryLedger, connect_read_only
from .governed_promotion import audit_changes
from .observer import open_findings
from .trust import ArtifactVault

RANGES = (7, 30, 90)
CLAIM_LIMIT = 500
STALE_REQUEST_SECONDS = 60
SOURCES = {
    'ledger': 'forged.db', 'governance': 'runtime.db', 'identities': 'identities.db', 'working': 'working.db',
    'journal': 'events.db', 'cognition': 'cognition.db', 'knowledge': 'knowledge.db', 'regressions': 'regressions.db',
    'observer': 'observer.db',
}


def _rows(db, sql, *args):
    return [dict(row) for row in db.execute(sql, args)]


def _ledger(db, days, namespace):
    scope, args = ('', ()) if namespace is None else (' AND namespace=?', (namespace,))
    first = date.today() - timedelta(days=days - 1)
    since = int(datetime.combine(first, datetime.min.time()).timestamp() * 1e9)
    counts = {}
    for row in db.execute("SELECT date(created_at/1000000000,'unixepoch','localtime') AS day,action,COUNT(*) AS n FROM forged_events WHERE created_at>=?"
                          + scope + ' GROUP BY day,action', (since, *args)):
        counts.setdefault(row['day'], {})[row['action']] = row['n']
    activity = []
    for offset in range(days):  # quiet days are real zeros, so keep them
        day = (first + timedelta(days=offset)).isoformat()
        activity.append({'day': day, **{action: counts.get(day, {}).get(action, 0) for action in ('forge', 'correct', 'invalidate')}})
    events = _rows(db, 'SELECT id,namespace,subject,action,claim,reason,evidence,reviewer,event_hash,created_at/1000000 AS at_ms FROM forged_events WHERE created_at>=?'
                   + scope + ' ORDER BY id DESC LIMIT 50', since, *args)
    for event in events:
        governed = event['reason'].startswith('promotion:')
        evidence = event.pop('evidence')
        details = json.loads(evidence) if governed else {}
        event.update(governed=governed, evaluators=details.get('evaluators', []), artifacts=len(details.get('artifacts', [])),
                     claim=event['claim'][:CLAIM_LIMIT], truncated=len(event['claim']) > CLAIM_LIMIT,
                     reason=event['reason'].partition(' ')[2] if governed else event['reason'])
    active = db.execute("SELECT COUNT(*) FROM forged_events WHERE action!='invalidate' AND id IN (SELECT MAX(id) FROM forged_events GROUP BY namespace,subject)").fetchone()[0]
    return {'active_claims': active, 'entries': db.execute('SELECT COUNT(*) FROM forged_events').fetchone()[0],
            'namespaces': [row[0] for row in db.execute('SELECT DISTINCT namespace FROM forged_events ORDER BY namespace')],
            'activity': activity, 'events': events}


def _governance(db, now):
    requests = _rows(db, '''SELECT p.digest,p.state,p.event_id,p.detail,p.request,p.created_at*1000 AS created_ms,p.updated_at*1000 AS at_ms,a.owner_id AS owner
        FROM promotions p LEFT JOIN approvals a ON a.id=p.approval_id ORDER BY p.created_at DESC,p.rowid DESC LIMIT 50''')
    for row in requests:
        request = json.loads(row.pop('request'))
        row.update(kind=request['format'].split('-')[1], namespace=request['namespace'], subject=request['subject'])
    return {
        'requests': requests,
        'states': {row['state']: row['n'] for row in db.execute('SELECT state,COUNT(*) AS n FROM promotions GROUP BY state')},
        'interrupted': db.execute("SELECT COUNT(*) FROM promotions WHERE state='authorized' AND updated_at<?", (now - STALE_REQUEST_SECONDS,)).fetchone()[0],
        'approvals': _rows(db, 'SELECT id,owner_id AS owner,subject_hash,expires_at*1000 AS expires_ms FROM approvals WHERE consumed=0 AND expires_at>? ORDER BY expires_at LIMIT 50', now),
        'benchmarks': _rows(db, 'SELECT suite,revision,COUNT(*) AS samples,AVG(score) AS accuracy,MAX(created_at)*1000 AS at_ms FROM benchmark_results GROUP BY suite,revision ORDER BY at_ms DESC LIMIT 20'),
    }


def _identities(db, now):
    return _rows(db, 'SELECT id,label,role,enabled,revoked_at*1000 AS revoked_ms,revocation_reason FROM evaluators ORDER BY enabled DESC,role DESC,id')


def _working(db, now):
    active, sessions, soonest = db.execute('SELECT COUNT(*),COUNT(DISTINCT session_id),MIN(expires_at)*1000 FROM working_memories WHERE expires_at>? AND promoted_event_id IS NULL', (now,)).fetchone()
    return {'active': active, 'sessions': sessions, 'next_expiry_ms': soonest}


def _journal(db, now):
    return _rows(db, 'SELECT id,namespace,source,topic,created_at*1000 AS at_ms FROM events ORDER BY id DESC LIMIT 20')


def _cognition(db, now):
    return _rows(db, 'SELECT namespace,domain,COUNT(*) AS samples,AVG((prediction-actual)*(prediction-actual)) AS brier FROM self_assessments GROUP BY namespace,domain ORDER BY samples DESC LIMIT 20')


def _knowledge(db, now):
    return {'states': {row['state']: row['n'] for row in db.execute('SELECT state,COUNT(*) AS n FROM learning_queue GROUP BY state')},
            'open': _rows(db, "SELECT id,namespace,subject,reason,state,attempts FROM learning_queue WHERE state!='done' ORDER BY id LIMIT 20")}


def _regressions(db, now):
    return {'scores': _rows(db, 'SELECT agent,domain,revision,AVG(score) AS score,COUNT(*) AS samples,COUNT(DISTINCT benchmark) AS benchmarks,MIN(id) AS first FROM evaluations WHERE held_out=1 GROUP BY agent,domain,revision ORDER BY agent,domain,first LIMIT 60'),
            'proposals': _rows(db, "SELECT id,agent,domain,baseline_revision,candidate_revision FROM recovery_proposals WHERE state='review_required' ORDER BY id DESC LIMIT 20")}


class IntegrityMonitor:
    """Re-verifies the ledger and evidence in the background, so requests never wait for it.

    Hashing cost grows with the ledger and the evidence files. Resting 20x as long as the
    last run took keeps it under about 5% of one core.
    """
    MIN_INTERVAL = 30

    def __init__(self, root):
        self.root = Path(root)
        self._result = {'state': 'checking'}
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name='poi-integrity', daemon=True)

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()

    @property
    def result(self):
        return self._result

    def check(self):
        started = time.monotonic()
        try:
            result = self._verify()
        except (sqlite3.Error, OSError, ValueError, KeyError, TypeError) as error:
            result = {'state': 'error', 'detail': str(error)}
        self._result = {**result, 'checked_ms': int(time.time() * 1000)}
        return time.monotonic() - started

    def _verify(self):
        path = self.root/SOURCES['ledger']
        if not path.is_file():
            return {'state': 'missing'}
        with ForgedMemoryLedger(path, read_only=True) as ledger:
            runtime = self.root/SOURCES['governance']
            if runtime.is_file():
                # A vault that does not exist yet must not be created by looking at it.
                vault = self.root/'private-artifacts'
                with closing(connect_read_only(runtime)) as db:
                    audit = audit_changes(db, ledger, ArtifactVault(vault) if vault.is_dir() else _NoVault())
            else:
                state = ledger.verify()
                audit = {'ok': state['ok'], 'ledger': state, 'changes': 0, 'failures': []}
        return {'state': 'ok' if audit['ok'] else 'failed', 'ledger': audit['ledger'], 'changes': audit['changes'],
                'failures': audit['failures'][:50], 'failure_count': len(audit['failures'])}

    def _run(self):
        elapsed = self.check()
        while not self._stop.wait(max(self.MIN_INTERVAL, 20 * elapsed)):
            elapsed = self.check()


class _NoVault:
    @staticmethod
    def verify(digest):
        return False


def _observer(db, now):
    scan = db.execute('SELECT at FROM scans').fetchone()
    findings = [{**{key: row[key] for key in ('id', 'kind', 'level', 'namespace', 'subject', 'detail', 'action')}, 'since_ms': row['first_at'] * 1000} for row in open_findings(db)]
    return {'scanned_ms': scan['at'] * 1000 if scan else None, 'findings': findings}


class StateReader:
    def __init__(self, root, integrity=None):
        self.root = Path(root)
        self.integrity = integrity or IntegrityMonitor(root)

    def snapshot(self, days=30, namespace=None):
        if days not in RANGES:
            raise ValueError('days must be one of ' + ', '.join(map(str, RANGES)))
        now = int(time.time())
        readers = {
            'ledger': lambda db: _ledger(db, days, namespace), 'governance': lambda db: _governance(db, now),
            'identities': lambda db: _identities(db, now), 'working': lambda db: _working(db, now),
            'journal': lambda db: _journal(db, now), 'cognition': lambda db: _cognition(db, now),
            'knowledge': lambda db: _knowledge(db, now), 'regressions': lambda db: _regressions(db, now),
            'observer': lambda db: _observer(db, now),
        }
        data, sources = {}, {}
        for name, read in readers.items():
            data[name], sources[name] = self._load(name, read)
        integrity = self.integrity.result
        return {'version': 1, 'sources': sources, 'integrity': integrity, 'alerts': alerts(data, sources, integrity), **data}

    def _load(self, name, read):
        path = self.root/SOURCES[name]
        if not path.is_file():
            return None, {'file': SOURCES[name], 'state': 'missing'}
        try:
            with closing(connect_read_only(path)) as db:
                return read(db), {'file': SOURCES[name], 'state': 'ok'}
        except (sqlite3.Error, ValueError, KeyError, TypeError, IndexError) as error:
            return None, {'file': SOURCES[name], 'state': 'unreadable', 'detail': str(error)}


def _count(n, one, many):
    return f'{n} {one if n == 1 else many}'


def alerts(data, sources, integrity):
    """What needs a person, most serious first."""
    found = []
    def add(level, title, action):
        found.append({'level': level, 'title': title, 'action': action})
    if integrity['state'] == 'failed':
        if not integrity['ledger']['ok']:
            add('critical', f"Ledger hash chain is broken at event {integrity['ledger']['failed_id']}", 'Stop writing to it and compare it with your last signed checkpoint.')
        if integrity['failure_count']:
            add('critical', _count(integrity['failure_count'], 'applied change fails its audit', 'audit checks fail on applied changes'), 'Run the audit command to list the affected requests and files.')
    elif integrity['state'] == 'error':
        add('serious', 'Integrity check could not run', integrity['detail'])
    for name, source in sources.items():
        if source['state'] == 'unreadable':
            add('serious', f"{source['file']} could not be read", source['detail'])
    governance, identities = data['governance'], data['identities']
    if governance and governance['interrupted']:
        add('warning', _count(governance['interrupted'], 'authorized request was interrupted', 'authorized requests were interrupted'), 'Run the recover command to finish.')
    if data['regressions'] and (proposals := data['regressions']['proposals']):
        named = [f"{p['agent']} {p['domain']} ({p['baseline_revision']} to {p['candidate_revision']})" for p in proposals[:3]]
        more = f' and {len(proposals) - 3} more' if len(proposals) > 3 else ''
        add('warning', _count(len(proposals), 'regression is waiting for review', 'regressions are waiting for review'), ', '.join(named) + more + '.')
    if data['observer']:
        serious = [f for f in data['observer']['findings'] if f['level'] == 'serious' and not (f['kind'] == 'regression' and data['regressions'] and data['regressions']['proposals'])]
        if serious:
            add('serious', _count(len(serious), 'serious observer finding', 'serious observer findings'), '; '.join(f"{f['subject']}: {f['kind']}" for f in serious[:3]) + '.')
    if identities is not None:
        active = [row['role'] for row in identities if row['enabled']]
        if 'owner' not in active:
            add('warning', 'No active owner', 'Nothing can be approved until you enroll an owner or use set-role.')
        if active.count('evaluator') < 2:
            add('warning', 'Fewer than two active evaluators', 'No request can reach its quorum.')
    order = ('critical', 'serious', 'warning')
    return sorted(found, key=lambda alert: order.index(alert['level']))
