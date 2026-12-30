"""Functional cognitive architecture inspired by memory science, not conscious AI."""
from __future__ import annotations
import json
import sqlite3
import time
from pathlib import Path

SCHEMA='''
CREATE TABLE IF NOT EXISTS episodes(id INTEGER PRIMARY KEY, namespace TEXT NOT NULL, session TEXT NOT NULL, event TEXT NOT NULL, outcome TEXT NOT NULL, created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS self_assessments(id INTEGER PRIMARY KEY, namespace TEXT NOT NULL, domain TEXT NOT NULL, prediction REAL NOT NULL CHECK(prediction BETWEEN 0 AND 1), actual INTEGER NOT NULL CHECK(actual IN (0,1)), created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS ethical_reviews(id INTEGER PRIMARY KEY, namespace TEXT NOT NULL, action TEXT NOT NULL, risk TEXT NOT NULL, decision TEXT NOT NULL, rationale TEXT NOT NULL, created_at INTEGER NOT NULL);
'''

class CognitiveMind:
    def __init__(self,path):
        self.db=sqlite3.connect(str(path),isolation_level=None)
        self.db.row_factory=sqlite3.Row
        self.db.executescript(SCHEMA)
    def __enter__(self):return self
    def __exit__(self,*_):self.db.close()
    def episode(self,namespace,session,event,outcome):
        if not all(isinstance(x,str) and x.strip() for x in (namespace,session,event,outcome)):raise ValueError('nonempty episode fields required')
        return self.db.execute('INSERT INTO episodes(namespace,session,event,outcome,created_at) VALUES(?,?,?,?,?)',(namespace,session,event,outcome,int(time.time()))).lastrowid
    def recall_episodes(self,namespace,limit=20):
        return [dict(r) for r in self.db.execute('SELECT * FROM episodes WHERE namespace=? ORDER BY id DESC LIMIT ?',(namespace,max(1,min(int(limit),100))))]
    def evaluate_prediction(self,namespace,domain,prediction,actual):
        if not 0<=prediction<=1 or actual not in (0,1):raise ValueError('prediction must be [0,1], outcome 0 or 1')
        self.db.execute('INSERT INTO self_assessments(namespace,domain,prediction,actual,created_at) VALUES(?,?,?,?,?)',(namespace,domain,prediction,actual,int(time.time())))
    def calibration(self,namespace,domain):
        rows=self.db.execute('SELECT prediction,actual FROM self_assessments WHERE namespace=? AND domain=?',(namespace,domain)).fetchall()
        return {'samples':len(rows),'brier_score':sum((r['prediction']-r['actual'])**2 for r in rows)/len(rows) if rows else None}
    def conscience_check(self,namespace,action,risk,authorized=False):
        """Governance gate, not moral awareness or subjective conscience."""
        if not action.strip() or not risk.strip():raise ValueError('action and risk required')
        decision='review_required' if not authorized else 'authorized_for_review'
        self.db.execute('INSERT INTO ethical_reviews(namespace,action,risk,decision,rationale,created_at) VALUES(?,?,?,?,?,?)',(namespace,action,risk,decision,'Human review required before external effects',int(time.time())))
        return {'decision':decision,'may_execute':False}
