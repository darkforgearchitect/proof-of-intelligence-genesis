"""Evidence-governed learning memory. No autonomous model-weight modification."""
import hashlib,json,sqlite3,uuid
from datetime import datetime,timezone
SCHEMA='''CREATE TABLE IF NOT EXISTS claims(id TEXT PRIMARY KEY,statement TEXT NOT NULL,statement_hash TEXT NOT NULL,created_at TEXT NOT NULL,status TEXT NOT NULL CHECK(status IN ('unverified','supported','contested','rejected')));
CREATE TABLE IF NOT EXISTS observations(id TEXT PRIMARY KEY,claim_id TEXT NOT NULL REFERENCES claims(id),provider TEXT NOT NULL,source_id TEXT NOT NULL,source_url TEXT NOT NULL,stance TEXT NOT NULL CHECK(stance IN ('supports','contradicts','unclear')),evidence_hash TEXT NOT NULL,created_at TEXT NOT NULL,UNIQUE(claim_id,provider,source_id,stance));
CREATE TABLE IF NOT EXISTS skills(agent_id TEXT NOT NULL,benchmark TEXT NOT NULL,version TEXT NOT NULL,successes INTEGER NOT NULL DEFAULT 0,failures INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(agent_id,benchmark,version));
CREATE TABLE IF NOT EXISTS learning_events(id TEXT PRIMARY KEY,kind TEXT NOT NULL,payload_json TEXT NOT NULL,created_at TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS no_observation_edit BEFORE UPDATE ON observations BEGIN SELECT RAISE(ABORT,'append-only'); END;
CREATE TRIGGER IF NOT EXISTS no_observation_delete BEFORE DELETE ON observations BEGIN SELECT RAISE(ABORT,'append-only'); END;'''
def init(conn):conn.execute('PRAGMA foreign_keys=ON');conn.executescript(SCHEMA)
def now():return datetime.now(timezone.utc).isoformat()
def event(conn,kind,payload):conn.execute('INSERT INTO learning_events VALUES(?,?,?,?)',(uuid.uuid4().hex,kind,json.dumps(payload,sort_keys=True),now()))
def learn_claim(conn,statement):
 if not isinstance(statement,str) or not 5<=len(statement.strip())<=5000:raise ValueError('Invalid claim')
 init(conn);ident=uuid.uuid4().hex;h=hashlib.sha256(statement.strip().encode()).hexdigest()
 with conn:
  conn.execute('INSERT INTO claims VALUES(?,?,?,?,?)',(ident,statement.strip(),h,now(),'unverified'))
  event(conn,'claim_proposed',{'claim_id':ident})
 return ident

def observe(conn,claim_id,provider,source_id,source_url,stance,evidence):
 if stance not in ('supports','contradicts','unclear'):raise ValueError('Invalid stance')
 if not provider or not source_id or not source_url or not isinstance(evidence,str) or not evidence:raise ValueError('Evidence required')
 init(conn)
 with conn:
  conn.execute('INSERT INTO observations VALUES(?,?,?,?,?,?,?,?)',(uuid.uuid4().hex,claim_id,provider,source_id,source_url,stance,hashlib.sha256(evidence.encode()).hexdigest(),now()))
  event(conn,'evidence_observed',{'claim_id':claim_id,'provider':provider,'stance':stance})

def assess(conn,claim_id):
 init(conn)
 rows=conn.execute('SELECT provider,source_id,stance FROM observations WHERE claim_id=?',(claim_id,)).fetchall()
 support={(p,s) for p,s,v in rows if v=='supports'}
 oppose={(p,s) for p,s,v in rows if v=='contradicts'}
 # Provider diversity is a screening heuristic, NOT independent corroboration.
 diversity=len({p for p,_ in support})
 status='contested' if oppose else 'supported' if len(support)>=2 and diversity>=2 else 'unverified'
 return {'status':status,'supporting_sources':len(support),'contradicting_sources':len(oppose),'provider_diversity':diversity,'requires_human_review':True}

def update_skill(conn,agent_id,benchmark,version,passed):
 if type(passed) is not bool:raise ValueError('Boolean outcome required')
 init(conn)
 with conn:
  conn.execute('INSERT INTO skills(agent_id,benchmark,version,successes,failures) VALUES(?,?,?,?,?) ON CONFLICT(agent_id,benchmark,version) DO UPDATE SET successes=successes+excluded.successes,failures=failures+excluded.failures',(agent_id,benchmark,version,int(passed),int(not passed)))
  event(conn,'skill_evaluated',{'agent_id':agent_id,'benchmark':benchmark,'version':version,'passed':passed})

def competence(conn,agent_id,benchmark,version):
 init(conn);row=conn.execute('SELECT successes,failures FROM skills WHERE agent_id=? AND benchmark=? AND version=?',(agent_id,benchmark,version)).fetchone()
 s,f=row if row else (0,0)
 # Beta(1,1) posterior; a descriptive estimate, not a guarantee of intelligence.
 return {'successes':s,'failures':f,'posterior_mean':(s+1)/(s+f+2),'benchmark':benchmark,'version':version}
