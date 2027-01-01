"""PoI v2 governance and evaluation primitives. No arbitrary code execution."""
from __future__ import annotations
import hashlib
import json
import sqlite3
import time
from pathlib import Path
from .trust import canonical, transaction, EvaluatorRegistry

SCHEMA='''
CREATE TABLE IF NOT EXISTS approvals(id TEXT PRIMARY KEY, subject_hash TEXT NOT NULL, owner_id TEXT NOT NULL, expires_at INTEGER NOT NULL, signature TEXT NOT NULL, consumed INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS benchmark_results(id INTEGER PRIMARY KEY, suite TEXT NOT NULL, revision TEXT NOT NULL, case_id TEXT NOT NULL, score REAL NOT NULL, evidence_hash TEXT NOT NULL, created_at INTEGER NOT NULL, UNIQUE(suite,revision,case_id));
CREATE TABLE IF NOT EXISTS promotions(digest TEXT PRIMARY KEY, approval_id TEXT NOT NULL UNIQUE REFERENCES approvals(id), request TEXT NOT NULL, content TEXT NOT NULL, attestations TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN ('authorized','committed','rejected')), event_id INTEGER, detail TEXT NOT NULL DEFAULT '', created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS schedules(name TEXT PRIMARY KEY, interval_seconds INTEGER NOT NULL, next_due INTEGER NOT NULL);
'''

class GovernanceRuntime:
    def __init__(self,path,registry: EvaluatorRegistry):
        self.db=sqlite3.connect(str(path),isolation_level=None,timeout=15)
        self.db.row_factory=sqlite3.Row
        self.db.executescript(SCHEMA)
        self.registry=registry
    def close(self):self.db.close()
    def approval_payload(self,approval_id,subject_hash,owner_id,expires_at):
        return {'format':'poi-approval-v1','approval_id':approval_id,'subject_hash':subject_hash,'owner_id':owner_id,'expires_at':expires_at}
    def register_approval(self,payload,signature):
        if not isinstance(payload,dict) or set(payload)!={'format','approval_id','subject_hash','owner_id','expires_at'}:raise ValueError('invalid approval')
        if payload['format']!='poi-approval-v1' or type(payload['expires_at']) is not int or payload['expires_at']<=int(time.time()):raise ValueError('invalid or expired approval')
        self._require_owner_signature(payload,signature)
        self.db.execute('INSERT INTO approvals(id,subject_hash,owner_id,expires_at,signature) VALUES(?,?,?,?,?)',(payload['approval_id'],payload['subject_hash'],payload['owner_id'],payload['expires_at'],signature))
    def _require_owner_signature(self,payload,signature):
        owner=self.registry.active(payload['owner_id'],'owner')
        if owner is None:raise PermissionError('active owner identity not enrolled')
        if not owner.verify(signature,canonical(payload)):raise PermissionError('invalid owner signature')
        return owner
    def approval_owner(self,approval_id,subject_hash):
        """Re-verify a stored approval's signature and signer; ignores expiry and use."""
        row=self.db.execute('SELECT * FROM approvals WHERE id=? AND subject_hash=?',(approval_id,subject_hash)).fetchone()
        if row is None:raise PermissionError('approval missing for this subject')
        return self._require_owner_signature(self.approval_payload(row['id'],row['subject_hash'],row['owner_id'],row['expires_at']),row['signature'])
    def consume_approval(self,approval_id,subject_hash):
        with transaction(self.db):self._consume(approval_id,subject_hash)
    def _consume(self,approval_id,subject_hash):
        """Use an approval inside the caller's transaction, so its effect and its use commit together."""
        cur=self.db.execute('UPDATE approvals SET consumed=1 WHERE id=? AND subject_hash=? AND consumed=0 AND expires_at>?',(approval_id,subject_hash,int(time.time())))
        if cur.rowcount!=1:raise PermissionError('approval missing, expired or already used')
        # Owner may have been revoked, or the row planted, since registration.
        self.approval_owner(approval_id,subject_hash)
    def independent_quorum(self,payload,attestations,minimum=2,exclude=()):
        """Count distinct active evaluators, by id and key, whose signature supports payload."""
        if minimum<2:raise ValueError('minimum independent quorum is two')
        if len(attestations)>100:raise ValueError('too many attestations')
        signers={}
        for entry in attestations:
            if not isinstance(entry,dict) or entry.get('decision')!='supported':continue
            identity=self.registry.active(entry.get('evaluator_id'),'evaluator')
            if identity is None or identity.id in exclude:continue
            if identity.verify(entry.get('signature'),canonical({'payload':payload,'decision':'supported','evaluator_id':identity.id})):
                signers.setdefault(identity.public_key,identity.id)
        return {'qualified':len(signers)>=minimum,'independent_signers':len(signers),'signers':sorted(signers.values())}
    def benchmark(self,suite,revision,cases,approval_id):
        if not 1<=len(cases)<=100:raise ValueError('bounded benchmark suite required')
        for case in cases:
            if set(case)!={'id','expected','actual'} or not all(isinstance(case[k],str) for k in case):raise ValueError('invalid benchmark case')
        if len({case['id'] for case in cases})!=len(cases):raise ValueError('duplicate benchmark case id')
        subject_hash=hashlib.sha256(canonical({'suite':suite,'revision':revision,'cases':cases})).hexdigest()
        results=[float(case['expected']==case['actual']) for case in cases]
        now=int(time.time())
        with transaction(self.db):
            self._consume(approval_id,subject_hash)
            self.db.executemany('INSERT INTO benchmark_results(suite,revision,case_id,score,evidence_hash,created_at) VALUES(?,?,?,?,?,?)',
                [(suite,revision,case['id'],score,hashlib.sha256(canonical(case)).hexdigest(),now) for case,score in zip(cases,results)])
        return {'suite':suite,'revision':revision,'samples':len(results),'accuracy':sum(results)/len(results)}
    def schedule(self,name,interval_seconds):
        if not 60<=interval_seconds<=604800:raise ValueError('interval outside limits')
        self.db.execute('INSERT INTO schedules(name,interval_seconds,next_due) VALUES(?,?,?) ON CONFLICT(name) DO UPDATE SET interval_seconds=excluded.interval_seconds',(name,interval_seconds,int(time.time())+interval_seconds))
    def due(self):
        now=int(time.time())
        with transaction(self.db):
            rows=self.db.execute('SELECT name,interval_seconds FROM schedules WHERE next_due<=?',(now,)).fetchall()
            for row in rows:self.db.execute('UPDATE schedules SET next_due=? WHERE name=?',(now+row['interval_seconds'],row['name']))
        return [row['name'] for row in rows]
    def telemetry(self):
        rows=self.db.execute('SELECT suite,revision,COUNT(*) AS samples,AVG(score) AS accuracy FROM benchmark_results GROUP BY suite,revision').fetchall()
        return {'evaluations':[dict(r) for r in rows],'pending_approvals':self.db.execute('SELECT COUNT(*) FROM approvals WHERE consumed=0 AND expires_at>?',(int(time.time()),)).fetchone()[0],
            'promotions':{r['state']:r['n'] for r in self.db.execute('SELECT state,COUNT(*) AS n FROM promotions GROUP BY state')}}
