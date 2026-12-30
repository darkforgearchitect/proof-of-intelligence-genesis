"""Genesis Mind: durable, bounded, evidence-governed learning loop."""
import json,sqlite3,uuid
from datetime import datetime,timezone,timedelta
from .learning import init as init_learning,learn_claim,assess,competence
SCHEMA='''CREATE TABLE IF NOT EXISTS mind_tasks(task_id TEXT PRIMARY KEY,kind TEXT NOT NULL CHECK(kind IN ('research','review','benchmark')),subject_id TEXT NOT NULL,priority INTEGER NOT NULL CHECK(priority BETWEEN 1 AND 10),status TEXT NOT NULL CHECK(status IN ('queued','leased','done','cancelled')),due_at TEXT NOT NULL,attempts INTEGER NOT NULL DEFAULT 0,lease_until TEXT,created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS mind_due ON mind_tasks(status,due_at,priority);
CREATE TABLE IF NOT EXISTS mind_decisions(decision_id TEXT PRIMARY KEY,subject_id TEXT NOT NULL,decision TEXT NOT NULL CHECK(decision IN ('proposed','approved','rejected')),reviewer_id TEXT NOT NULL,reason TEXT NOT NULL,created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS mind_events(event_id TEXT PRIMARY KEY,kind TEXT NOT NULL,payload_json TEXT NOT NULL,created_at TEXT NOT NULL);
'''
def utc():return datetime.now(timezone.utc)
def stamp(t):return t.isoformat()
def init(conn):init_learning(conn);conn.executescript(SCHEMA)
def queue(conn,kind,subject_id,priority=5,delay_seconds=0):
 init(conn)
 if kind not in ('research','review','benchmark') or not subject_id or not 1<=priority<=10 or not 0<=delay_seconds<=31536000:raise ValueError('Invalid task')
 task_id=uuid.uuid4().hex
 with conn:
  conn.execute('INSERT INTO mind_tasks(task_id,kind,subject_id,priority,status,due_at,created_at) VALUES(?,?,?,?,?,?,?)',(task_id,kind,subject_id,priority,'queued',stamp(utc()+timedelta(seconds=delay_seconds)),stamp(utc())))
 return task_id

def next_task(conn,lease_seconds=300):
 init(conn)
 if not 1<=lease_seconds<=3600:raise ValueError('Invalid lease')
 conn.execute('BEGIN IMMEDIATE')
 try:
  # Expired leases are recoverable after process crashes.
  conn.execute("UPDATE mind_tasks SET status='queued',lease_until=NULL WHERE status='leased' AND lease_until<?",(stamp(utc()),))
  row=conn.execute("SELECT task_id,kind,subject_id,attempts FROM mind_tasks WHERE status='queued' AND due_at<=? AND attempts<5 ORDER BY priority DESC,due_at,task_id LIMIT 1",(stamp(utc()),)).fetchone()
  if row:conn.execute("UPDATE mind_tasks SET status='leased',attempts=attempts+1,lease_until=? WHERE task_id=?",(stamp(utc()+timedelta(seconds=lease_seconds)),row[0]))
  conn.commit()
 except BaseException:conn.rollback();raise
 return None if row is None else {'task_id':row[0],'kind':row[1],'subject_id':row[2],'attempt':row[3]+1}

def finish(conn,task_id,notes):
 init(conn)
 if not isinstance(notes,str) or not notes.strip() or len(notes)>2000:raise ValueError('Notes required')
 with conn:
  changed=conn.execute("UPDATE mind_tasks SET status='done',lease_until=NULL WHERE task_id=? AND status='leased'",(task_id,)).rowcount
  if changed!=1:raise ValueError('Task not leased')
  conn.execute('INSERT INTO mind_events VALUES(?,?,?,?)',(uuid.uuid4().hex,'task_finished',json.dumps({'task_id':task_id,'notes':notes}),stamp(utc())))

def decide(conn,subject_id,decision,reviewer_id,reason):
 init(conn)
 if decision not in ('proposed','approved','rejected') or not reviewer_id.strip() or not reason.strip():raise ValueError('Review required')
 with conn:conn.execute('INSERT INTO mind_decisions VALUES(?,?,?,?,?,?)',(uuid.uuid4().hex,subject_id,decision,reviewer_id,reason,stamp(utc())))
 return {'subject_id':subject_id,'decision':decision,'reviewer_id':reviewer_id}

def learning_status(conn,claim_id,agent_id,benchmark,version):
 init(conn)
 return {'claim':assess(conn,claim_id),'competence':competence(conn,agent_id,benchmark,version),'approval_required':True}
