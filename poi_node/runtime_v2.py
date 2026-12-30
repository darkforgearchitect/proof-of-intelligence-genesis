"""PoI v2 governance and evaluation primitives. No arbitrary code execution."""
from __future__ import annotations
import base64
import hashlib
import json
import sqlite3
import time
from pathlib import Path
from .trust import canonical, EvaluatorRegistry
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

SCHEMA='''
CREATE TABLE IF NOT EXISTS approvals(id TEXT PRIMARY KEY, subject_hash TEXT NOT NULL, owner_id TEXT NOT NULL, expires_at INTEGER NOT NULL, signature TEXT NOT NULL, consumed INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS benchmark_results(id INTEGER PRIMARY KEY, suite TEXT NOT NULL, revision TEXT NOT NULL, case_id TEXT NOT NULL, score REAL NOT NULL, evidence_hash TEXT NOT NULL, created_at INTEGER NOT NULL, UNIQUE(suite,revision,case_id));
CREATE TABLE IF NOT EXISTS schedules(name TEXT PRIMARY KEY, interval_seconds INTEGER NOT NULL, next_due INTEGER NOT NULL);
'''

class GovernanceRuntime:
    def __init__(self,path,registry: EvaluatorRegistry):
        self.db=sqlite3.connect(str(path),isolation_level=None)
        self.db.row_factory=sqlite3.Row
        self.db.executescript(SCHEMA)
        self.registry=registry
    def close(self):self.db.close()
    def approval_payload(self,approval_id,subject_hash,owner_id,expires_at):
        return {'format':'poi-approval-v1','approval_id':approval_id,'subject_hash':subject_hash,'owner_id':owner_id,'expires_at':expires_at}
    def register_approval(self,payload,signature):
        if payload.get('format')!='poi-approval-v1' or payload['expires_at']<=int(time.time()):raise ValueError('invalid or expired approval')
        row=self.registry.db.execute('SELECT public_key FROM evaluators WHERE id=? AND enabled=1',(payload['owner_id'],)).fetchone()
        if row is None:raise PermissionError('owner identity not enrolled')
        Ed25519PublicKey.from_public_bytes(base64.b64decode(row[0])).verify(base64.b64decode(signature),canonical(payload))
        self.db.execute('INSERT INTO approvals(id,subject_hash,owner_id,expires_at,signature) VALUES(?,?,?,?,?)',(payload['approval_id'],payload['subject_hash'],payload['owner_id'],payload['expires_at'],signature))
    def consume_approval(self,approval_id,subject_hash):
        self.db.execute('BEGIN IMMEDIATE')
        try:
            cur=self.db.execute('UPDATE approvals SET consumed=1 WHERE id=? AND subject_hash=? AND consumed=0 AND expires_at>?',(approval_id,subject_hash,int(time.time())))
            if cur.rowcount!=1:raise PermissionError('approval missing, expired or already used')
            self.db.execute('COMMIT')
        except BaseException:
            self.db.execute('ROLLBACK');raise
    def independent_quorum(self,payload,attestations,minimum=2):
        if minimum<2:raise ValueError('minimum independent quorum is two')
        seen=set()
        for entry in attestations:
            identity=entry.get('evaluator_id')
            if identity in seen or entry.get('decision')!='supported':continue
            row=self.registry.db.execute('SELECT public_key FROM evaluators WHERE id=? AND enabled=1',(identity,)).fetchone()
            if not row:continue
            try:
                Ed25519PublicKey.from_public_bytes(base64.b64decode(row[0])).verify(base64.b64decode(entry['signature']),canonical({'payload':payload,'decision':'supported','evaluator_id':identity}))
                seen.add(identity)
            except (ValueError,KeyError,TypeError):pass
        return {'qualified':len(seen)>=minimum,'independent_signers':len(seen)}
    def benchmark(self,suite,revision,cases,approval_id):
        if not 1<=len(cases)<=100:raise ValueError('bounded benchmark suite required')
        subject_hash=hashlib.sha256(canonical({'suite':suite,'revision':revision,'cases':cases})).hexdigest()
        self.consume_approval(approval_id,subject_hash)
        results=[]
        for case in cases:
            if set(case)!={'id','expected','actual'} or not all(isinstance(case[k],str) for k in case):raise ValueError('invalid benchmark case')
            score=float(case['expected']==case['actual'])
            evidence=hashlib.sha256(canonical(case)).hexdigest()
            self.db.execute('INSERT INTO benchmark_results(suite,revision,case_id,score,evidence_hash,created_at) VALUES(?,?,?,?,?,?)',(suite,revision,case['id'],score,evidence,int(time.time())))
            results.append(score)
        return {'suite':suite,'revision':revision,'samples':len(results),'accuracy':sum(results)/len(results)}
    def schedule(self,name,interval_seconds):
        if not 60<=interval_seconds<=604800:raise ValueError('interval outside limits')
        self.db.execute('INSERT INTO schedules(name,interval_seconds,next_due) VALUES(?,?,?) ON CONFLICT(name) DO UPDATE SET interval_seconds=excluded.interval_seconds',(name,interval_seconds,int(time.time())+interval_seconds))
    def due(self):
        now=int(time.time())
        rows=self.db.execute('SELECT name,interval_seconds FROM schedules WHERE next_due<=?',(now,)).fetchall()
        for row in rows:self.db.execute('UPDATE schedules SET next_due=? WHERE name=?',(now+row['interval_seconds'],row['name']))
        return [row['name'] for row in rows]
    def telemetry(self):
        rows=self.db.execute('SELECT suite,revision,COUNT(*) AS samples,AVG(score) AS accuracy FROM benchmark_results GROUP BY suite,revision').fetchall()
        return {'evaluations':[dict(r) for r in rows],'pending_approvals':self.db.execute('SELECT COUNT(*) FROM approvals WHERE consumed=0 AND expires_at>?',(int(time.time()),)).fetchone()[0]}
