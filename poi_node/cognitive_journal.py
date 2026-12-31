"""Durable cognitive message journal with replay and consumer checkpoints."""
import hashlib
import json
import sqlite3
import time
from pathlib import Path

SCHEMA='''
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS events (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 event_key TEXT NOT NULL UNIQUE,
 namespace TEXT NOT NULL,
 source TEXT NOT NULL,
 topic TEXT NOT NULL,
 payload TEXT NOT NULL,
 digest TEXT NOT NULL,
 created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS cursors (
 consumer TEXT NOT NULL,
 namespace TEXT NOT NULL,
 last_id INTEGER NOT NULL DEFAULT 0,
 PRIMARY KEY(consumer,namespace)
);
CREATE INDEX IF NOT EXISTS events_by_namespace ON events(namespace,id);
CREATE TRIGGER IF NOT EXISTS events_immutable_update BEFORE UPDATE ON events BEGIN SELECT RAISE(ABORT,'event history immutable'); END;
CREATE TRIGGER IF NOT EXISTS events_immutable_delete BEFORE DELETE ON events BEGIN SELECT RAISE(ABORT,'event history immutable'); END;
'''

def _event(row):
    return {**json.loads(row['payload']),**{key:row[key] for key in row.keys() if key!='payload'}}

class CognitiveJournal:
    def __init__(self,path):
        self.db=sqlite3.connect(str(path),isolation_level=None,timeout=15)
        self.db.row_factory=sqlite3.Row
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.executescript(SCHEMA)
    def __enter__(self):return self
    def __exit__(self,*_):self.db.close()
    def publish(self,key,namespace,source,topic,payload):
        if not all(isinstance(v,str) and v.strip() for v in (key,namespace,source,topic)):
            raise ValueError('required event identifiers')
        data=json.dumps(payload,sort_keys=True,separators=(',',':'),ensure_ascii=False)
        if len(data)>65536:raise ValueError('payload exceeds 64 KiB')
        digest=hashlib.sha256(data.encode()).hexdigest()
        self.db.execute('BEGIN IMMEDIATE')
        try:
            old=self.db.execute('SELECT id,digest FROM events WHERE event_key=?',(key,)).fetchone()
            if old:
                if old['digest']!=digest:raise ValueError('idempotency key reused for different payload')
                event_id=old['id']
            else:
                event_id=self.db.execute('INSERT INTO events(event_key,namespace,source,topic,payload,digest,created_at) VALUES(?,?,?,?,?,?,?)',(key,namespace,source,topic,data,digest,int(time.time()))).lastrowid
            self.db.execute('COMMIT')
            return event_id
        except BaseException:
            self.db.execute('ROLLBACK')
            raise
    def pending(self,consumer,namespace,limit=50):
        row=self.db.execute('SELECT last_id FROM cursors WHERE consumer=? AND namespace=?',(consumer,namespace)).fetchone()
        last=row['last_id'] if row else 0
        return [dict(r) for r in self.db.execute('SELECT * FROM events WHERE namespace=? AND id>? ORDER BY id LIMIT ?',(namespace,last,max(1,min(int(limit),100))))]
    def position(self,consumer,namespace):
        row=self.db.execute('SELECT last_id FROM cursors WHERE consumer=? AND namespace=?',(consumer,namespace)).fetchone()
        return row['last_id'] if row else 0
    def messages(self,namespace,recipient,after,limit,newest=False,groups=()):
        """Messages from others to recipient, to one of its groups or to all, oldest first; newest picks the latest ones."""
        rows=self.db.execute("""SELECT id,source,created_at,payload FROM events WHERE namespace=? AND topic='message' AND id>? AND source!=?
            AND EXISTS(SELECT 1 FROM json_each(payload,'$.to') WHERE value IN ('all',?) OR value IN (SELECT value FROM json_each(?)))
            ORDER BY id """+('DESC' if newest else 'ASC')+' LIMIT ?',(namespace,after,recipient,recipient,json.dumps(list(groups)),limit)).fetchall()
        return [_event(row) for row in (reversed(rows) if newest else rows)]
    def by_topic(self,namespace,topics,after=0,limit=100,newest=True,thread=None):
        """Events of these topics, oldest first. thread keeps one conversation: its first message and all that follow in it."""
        rows=self.db.execute("""SELECT id,source,topic,created_at,payload FROM events WHERE namespace=? AND id>? AND topic IN (SELECT value FROM json_each(?))
            AND (? IS NULL OR id=? OR json_extract(payload,'$.thread')=?) ORDER BY id """+('DESC' if newest else 'ASC')+' LIMIT ?',(namespace,after,json.dumps(list(topics)),thread,thread,thread,limit)).fetchall()
        return [_event(row) for row in (reversed(rows) if newest else rows)]
    def event(self,namespace,event_id=None,key=None):
        row=self.db.execute('SELECT id,source,topic,created_at,payload FROM events WHERE namespace=? AND (id=? OR event_key=?)',(namespace,event_id,key)).fetchone()
        return _event(row) if row else None
    def acknowledge(self,consumer,namespace,event_id):
        self.db.execute('BEGIN IMMEDIATE')
        try:
            exists=self.db.execute('SELECT id FROM events WHERE id=? AND namespace=?',(event_id,namespace)).fetchone()
            if not exists:raise ValueError('event does not exist in namespace')
            self.db.execute('INSERT INTO cursors(consumer,namespace,last_id) VALUES(?,?,?) ON CONFLICT(consumer,namespace) DO UPDATE SET last_id=MAX(cursors.last_id,excluded.last_id)',(consumer,namespace,event_id))
            self.db.execute('COMMIT')
        except BaseException:
            self.db.execute('ROLLBACK')
            raise
    def verify(self):
        bad=[]
        for row in self.db.execute('SELECT id,payload,digest FROM events'):
            if hashlib.sha256(row['payload'].encode()).hexdigest()!=row['digest']:bad.append(row['id'])
        return {'ok':not bad,'invalid_ids':bad}
