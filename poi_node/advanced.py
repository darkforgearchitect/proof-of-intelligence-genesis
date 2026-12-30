"""PoI Genesis v0.2: artifact audits, checkpoints and local read-only status."""
import hashlib,json
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from .__main__ import connect,verify,report

def audit_artifacts(conn):
 results=[]
 for seq,path,expected in conn.execute('SELECT seq,evidence_path,evidence_hash FROM entries ORDER BY seq'):
  p=Path(path);valid=False;reason='missing_or_unsafe'
  if p.is_file() and not p.is_symlink() and p.stat().st_size<=100_000_000:
   h=hashlib.sha256()
   with p.open('rb') as f:
    for chunk in iter(lambda:f.read(65536),b''):h.update(chunk)
   valid=h.hexdigest()==expected;reason='ok' if valid else 'hash_mismatch'
  results.append({'seq':seq,'valid':valid,'reason':reason})
 return {'checked':len(results),'valid':all(x['valid'] for x in results),'entries':results}

def export_checkpoint(conn,path):
 state=verify(conn)
 if not state['valid']:raise ValueError('Ledger integrity failure')
 p=Path(path)
 with p.open('x',encoding='utf-8') as f:json.dump({'format':'poi-genesis-checkpoint-v1','count':state['checked'],'head':state['head']},f,sort_keys=True,indent=2)
 return str(p)

def verify_checkpoint(conn,path):
 data=json.loads(Path(path).read_text(encoding='utf-8'));state=verify(conn)
 return state['valid'] and data.get('head')==state['head'] and data.get('count')==state['checked']

def serve(db,port=8766):
 if not 1024<=port<=65535:raise ValueError('Invalid port')
 class Handler(BaseHTTPRequestHandler):
  def do_GET(self):
   c=connect(db)
   try:
    if self.path=='/health':result={'status':'ok','ledger':verify(c)}
    elif self.path=='/audit':result=audit_artifacts(c)
    else:self.send_error(404);return
    data=json.dumps(result).encode();self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Cache-Control','no-store');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
   finally:c.close()
 ThreadingHTTPServer(('127.0.0.1',port),Handler).serve_forever()
