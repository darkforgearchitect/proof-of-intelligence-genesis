"""Evidence-governed regression detection and recovery planning; no auto deployment."""
import sqlite3
import time
from pathlib import Path
from .forged_memory import connect_read_only

DDL='''
CREATE TABLE IF NOT EXISTS evaluations(id INTEGER PRIMARY KEY, agent TEXT NOT NULL, domain TEXT NOT NULL, revision TEXT NOT NULL, benchmark TEXT NOT NULL, held_out INTEGER NOT NULL CHECK(held_out IN (0,1)), score REAL NOT NULL CHECK(score BETWEEN 0 AND 1), evidence_ref TEXT NOT NULL, created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS changes(id INTEGER PRIMARY KEY, agent TEXT NOT NULL, revision TEXT NOT NULL, description TEXT NOT NULL, created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS recovery_proposals(id INTEGER PRIMARY KEY, agent TEXT NOT NULL, domain TEXT NOT NULL, baseline_revision TEXT NOT NULL, candidate_revision TEXT NOT NULL, reason TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'review_required');
'''

class RegressionSupervisor:
 def __init__(self,path,read_only=False):
  self.db=connect_read_only(path) if read_only else sqlite3.connect(str(path),isolation_level=None)
  self.db.row_factory=sqlite3.Row
  if not read_only:self.db.executescript(DDL)
 def __enter__(self):return self
 def __exit__(self,*_):self.db.close()
 def record(self,agent,domain,revision,benchmark,score,evidence_ref,held_out=True):
  if not all(isinstance(x,str) and x.strip() for x in (agent,domain,revision,benchmark,evidence_ref)) or not 0<=score<=1:raise ValueError('invalid evaluation')
  return self.db.execute('INSERT INTO evaluations(agent,domain,revision,benchmark,held_out,score,evidence_ref,created_at) VALUES(?,?,?,?,?,?,?,?)',(agent,domain,revision,benchmark,int(held_out),score,evidence_ref,int(time.time()))).lastrowid
 def change(self,agent,revision,description):
  if not all(isinstance(x,str) and x.strip() for x in (agent,revision,description)):raise ValueError('invalid change')
  self.db.execute('INSERT INTO changes(agent,revision,description,created_at) VALUES(?,?,?,?)',(agent,revision,description,int(time.time())))
 def compare(self,agent,domain,baseline,candidate,min_samples=3,threshold=0.05):
  if baseline==candidate or min_samples<1 or not 0<threshold<1:raise ValueError('invalid comparison')
  scores={}
  for revision in (baseline,candidate):
   rows=self.db.execute('SELECT benchmark,score FROM evaluations WHERE agent=? AND domain=? AND revision=? AND held_out=1',(agent,domain,revision)).fetchall()
   by_benchmark={}
   for row in rows:by_benchmark.setdefault(row['benchmark'],[]).append(row['score'])
   scores[revision]={k:sum(v)/len(v) for k,v in by_benchmark.items()}
  common=set(scores[baseline]) & set(scores[candidate])
  if len(common)<min_samples:return {'status':'insufficient_data','matched_benchmarks':len(common)}
  delta=sum(scores[candidate][k]-scores[baseline][k] for k in common)/len(common)
  status='regression' if delta<=-threshold else 'improvement' if delta>=threshold else 'stable'
  changes=[dict(r) for r in self.db.execute('SELECT revision,description FROM changes WHERE agent=? AND revision=?',(agent,candidate))]
  return {'status':status,'delta':round(delta,6),'matched_benchmarks':len(common),'possible_changes':changes,'causality_proven':False}
 def propose_recovery(self,agent,domain,baseline,candidate,threshold=0.05):
  result=self.compare(agent,domain,baseline,candidate,threshold=threshold)
  if result['status']!='regression':return {'created':False,'analysis':result}
  cur=self.db.execute('INSERT INTO recovery_proposals(agent,domain,baseline_revision,candidate_revision,reason) VALUES(?,?,?,?,?)',(agent,domain,baseline,candidate,'Held-out benchmark regression; investigate changes and retest'))
  return {'created':True,'proposal_id':cur.lastrowid,'state':'review_required','analysis':result}
