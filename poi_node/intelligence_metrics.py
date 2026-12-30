"""PoI Capability Index (PCI), 0-100; NOT a human IQ test or general intelligence proof."""
import json,math,sqlite3
from datetime import datetime,timezone
DOMAINS=('reasoning','knowledge','coding','research','planning','calibration','memory','safety')
SCHEMA='''CREATE TABLE IF NOT EXISTS capability_evaluations(id TEXT PRIMARY KEY,agent_id TEXT NOT NULL,domain TEXT NOT NULL,benchmark_id TEXT NOT NULL,benchmark_version TEXT NOT NULL,split TEXT NOT NULL CHECK(split IN ('held_out','development')),score REAL NOT NULL CHECK(score BETWEEN 0 AND 1),sample_count INTEGER NOT NULL CHECK(sample_count>0),evidence_hash TEXT NOT NULL,reviewer_id TEXT NOT NULL,contamination_status TEXT NOT NULL CHECK(contamination_status IN ('cleared','suspected','unknown')),created_at TEXT NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS unique_capability_evidence ON capability_evaluations(agent_id,benchmark_id,benchmark_version,evidence_hash);'''
def init(conn):conn.executescript(SCHEMA)
def wilson(success,total,z=1.96):
 if not 0<=success<=total or total<=0:raise ValueError('Invalid counts')
 p=success/total;d=1+z*z/total;c=(p+z*z/(2*total))/d;h=z*math.sqrt(p*(1-p)/total+z*z/(4*total*total))/d
 return max(0,c-h),min(1,c+h)
def add(conn,*,entry_id,agent_id,domain,benchmark_id,benchmark_version,split,score,sample_count,evidence_hash,reviewer_id,contamination_status):
 init(conn)
 if domain not in DOMAINS or split not in ('held_out','development') or contamination_status not in ('cleared','suspected','unknown'):raise ValueError('Invalid evaluation category')
 if not isinstance(score,(float,int)) or not math.isfinite(score) or not 0<=score<=1:raise ValueError('Invalid score')
 if type(sample_count) is not int or sample_count<=0 or not reviewer_id or len(evidence_hash)!=64:raise ValueError('Invalid evidence')
 with conn:conn.execute('INSERT INTO capability_evaluations VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(entry_id,agent_id,domain,benchmark_id,benchmark_version,split,score,sample_count,evidence_hash,reviewer_id,contamination_status,datetime.now(timezone.utc).isoformat()))
def report(conn,agent_id,min_domains=4,min_samples_per_domain=20):
 init(conn)
 rows=conn.execute("SELECT domain,score,sample_count,benchmark_id,benchmark_version,reviewer_id FROM capability_evaluations WHERE agent_id=? AND split='held_out' AND contamination_status='cleared'",(agent_id,)).fetchall()
 by={d:[] for d in DOMAINS}
 for d,s,n,b,v,r in rows:by[d].append((s,n,b,v,r))
 detail={};eligible=[]
 for d,items in by.items():
  n=sum(x[1] for x in items)
  if n==0:continue
  mean=sum(x[0]*x[1] for x in items)/n
  # Effective success count is rounded only for the approximate interval; continuous scores are not Bernoulli trials.
  lo,hi=wilson(round(mean*n),n)
  ok=n>=min_samples_per_domain and len({(x[2],x[3]) for x in items})>=1
  detail[d]={'score_0_100':round(mean*100,2),'samples':n,'approximate_interval_0_100':[round(lo*100,2),round(hi*100,2)],'eligible':ok,'reviewers':len({x[4] for x in items})}
  if ok:eligible.append(mean)
 # No overall index until sufficient domain coverage.
 index=round(sum(eligible)/len(eligible)*100,2) if len(eligible)>=min_domains else None
 return {'metric':'PoI Capability Index (PCI), not human IQ','agent_id':agent_id,'index_0_100':index,'covered_domains':len(eligible),'required_domains':min_domains,'domains':detail,'interpretation':'benchmark-specific; not proof of general intelligence'}
