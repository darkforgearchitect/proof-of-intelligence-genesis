"""One-shot, approved, bounded research discovery. Never auto-approves factual claims."""
import json
import sqlite3
import time
from pathlib import Path
from .grounding import google_grounding, crossref_doi

class ResearchWorker:
    def __init__(self, db_path):
        self.db = sqlite3.connect(str(db_path))
        self.db.execute('CREATE TABLE IF NOT EXISTS research_runs (id INTEGER PRIMARY KEY, topic TEXT NOT NULL, provider TEXT NOT NULL, state TEXT NOT NULL, created_at INTEGER NOT NULL, error TEXT)')
        self.db.execute('CREATE TABLE IF NOT EXISTS research_candidates (id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL REFERENCES research_runs(id), provider TEXT NOT NULL, locator TEXT NOT NULL, title TEXT NOT NULL, stance TEXT NOT NULL DEFAULT \'unclear\', UNIQUE(run_id,provider,locator))')
        self.db.commit()

    def close(self):
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self,*_):
        self.close()

    def run(self, topic, provider='google', approved=False, max_candidates=10):
        if approved is not True:
            raise PermissionError('owner approval required before external research')
        if not isinstance(topic,str) or not topic.strip() or len(topic)>500:
            raise ValueError('invalid topic')
        if provider not in ('google','crossref'):
            raise ValueError('unsupported provider')
        max_candidates=max(1,min(int(max_candidates),25))
        cur=self.db.execute('INSERT INTO research_runs(topic,provider,state,created_at) VALUES(?,?,?,?)',(topic,provider,'running',int(time.time())))
        run_id=cur.lastrowid
        self.db.commit()
        try:
            if provider=='google':
                found=google_grounding(topic)[:max_candidates]
            else:
                found=[crossref_doi(topic)]
            count=0
            for item in found:
                locator=str(item.get('url') or item.get('doi') or '')[:2000]
                if not locator:
                    continue
                self.db.execute('INSERT OR IGNORE INTO research_candidates(run_id,provider,locator,title,stance) VALUES(?,?,?,?,?)',(run_id,str(item.get('provider',provider)),locator,str(item.get('title',''))[:1000],'unclear'))
                count+=1
            self.db.execute('UPDATE research_runs SET state=? WHERE id=?',('completed',run_id))
            self.db.commit()
            return {'run_id':run_id,'state':'completed','candidate_count':count,'verified_claims':0}
        except Exception as exc:
            self.db.execute('UPDATE research_runs SET state=?,error=? WHERE id=?',('failed',type(exc).__name__,run_id))
            self.db.commit()
            raise

    def candidates(self,run_id):
        return [dict(zip(('provider','locator','title','stance'),row)) for row in self.db.execute('SELECT provider,locator,title,stance FROM research_candidates WHERE run_id=?',(run_id,))]
