import argparse,hashlib,json,math,sqlite3,uuid
from datetime import datetime,timezone
from pathlib import Path
SCHEMA='''CREATE TABLE IF NOT EXISTS entries(seq INTEGER PRIMARY KEY AUTOINCREMENT,id TEXT NOT NULL UNIQUE,agent TEXT NOT NULL,benchmark TEXT NOT NULL,version TEXT NOT NULL,evidence_path TEXT NOT NULL,evidence_hash TEXT NOT NULL,evaluator TEXT NOT NULL,metric TEXT NOT NULL,value REAL NOT NULL,unit TEXT NOT NULL,samples INTEGER NOT NULL CHECK(samples>0),passed INTEGER NOT NULL CHECK(passed IN(0,1)),timestamp TEXT NOT NULL,prev_hash TEXT NOT NULL,entry_hash TEXT NOT NULL UNIQUE);
CREATE TRIGGER IF NOT EXISTS no_edit BEFORE UPDATE ON entries BEGIN SELECT RAISE(ABORT,'immutable'); END;
CREATE TRIGGER IF NOT EXISTS no_remove BEFORE DELETE ON entries BEGIN SELECT RAISE(ABORT,'immutable'); END;'''
FIELDS=('id','agent','benchmark','version','evidence_path','evidence_hash','evaluator','metric','value','unit','samples','passed','timestamp','prev_hash')
def digest(x):return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
def connect(db):
 c=sqlite3.connect(db,timeout=10,isolation_level=None);c.execute('PRAGMA busy_timeout=10000');c.executescript(SCHEMA);return c
def record(c,a):
 p=Path(a.artifact)
 if not p.is_file() or p.is_symlink() or p.stat().st_size>100_000_000:raise ValueError('Evidence must be a regular file <=100 MB')
 for v in (a.agent,a.benchmark,a.version,a.evaluator,a.metric,a.unit):
  if not v.strip():raise ValueError('Empty field')
 if not math.isfinite(a.value) or a.samples<=0:raise ValueError('Invalid measurement')
 h=hashlib.sha256()
 with p.open('rb') as f:
  for chunk in iter(lambda:f.read(65536),b''):h.update(chunk)
 d=dict(id=uuid.uuid4().hex,agent=a.agent,benchmark=a.benchmark,version=a.version,evidence_path=str(p),evidence_hash=h.hexdigest(),evaluator=a.evaluator,metric=a.metric,value=float(a.value),unit=a.unit,samples=a.samples,passed=int(a.passed),timestamp=datetime.now(timezone.utc).isoformat())
 c.execute('BEGIN IMMEDIATE')
 try:
  row=c.execute('SELECT entry_hash FROM entries ORDER BY seq DESC LIMIT 1').fetchone();d['prev_hash']=row[0] if row else '0'*64
  d['entry_hash']=digest({k:d[k] for k in FIELDS})
  cols=FIELDS+('entry_hash',)
  c.execute('INSERT INTO entries('+','.join(cols)+') VALUES('+','.join('?' for _ in cols)+')',[d[k] for k in cols]);c.commit()
 except BaseException:c.rollback();raise
 return d['entry_hash']
def verify(c):
 prev='0'*64;n=0
 for row in c.execute('SELECT '+','.join(FIELDS)+',entry_hash FROM entries ORDER BY seq'):
  d=dict(zip(FIELDS+('entry_hash',),row))
  if d['prev_hash']!=prev or digest({k:d[k] for k in FIELDS})!=d['entry_hash']:return {'valid':False,'checked':n}
  prev=d['entry_hash'];n+=1
 return {'valid':True,'checked':n,'head':prev}
def report(c,agent):
 return [dict(benchmark=r[0],version=r[1],metric=r[2],unit=r[3],evaluations=r[4],passes=r[5],mean=r[6]) for r in c.execute('SELECT benchmark,version,metric,unit,COUNT(*),SUM(passed),AVG(value) FROM entries WHERE agent=? GROUP BY benchmark,version,metric,unit ORDER BY benchmark,version',(agent,))]
def main():
 ap=argparse.ArgumentParser();sub=ap.add_subparsers(dest='command',required=True)
 for cmd in ('init','record','verify','report'):
  x=sub.add_parser(cmd);x.add_argument('--db',default='poi.db')
  if cmd=='record':
   for k in ('agent','benchmark','version','artifact','evaluator','metric','unit'):x.add_argument('--'+k,required=True)
   x.add_argument('--value',type=float,required=True);x.add_argument('--samples',type=int,required=True);x.add_argument('--passed',action='store_true')
  if cmd=='report':x.add_argument('--agent',required=True)
 a=ap.parse_args();c=connect(a.db)
 result=({'initialized':a.db} if a.command=='init' else {'entry_hash':record(c,a)} if a.command=='record' else verify(c) if a.command=='verify' else report(c,a.agent))
 print(json.dumps(result,indent=2))
 if a.command=='verify' and not result['valid']:raise SystemExit(1)
if __name__=='__main__':main()
