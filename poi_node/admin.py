"""Explicit administrative commands; no network exposure by default."""
import argparse,json
from .__main__ import connect
from .advanced import audit_artifacts,export_checkpoint,verify_checkpoint,serve

def main():
 p=argparse.ArgumentParser();p.add_argument('command',choices=['audit','checkpoint','check-checkpoint','serve']);p.add_argument('--db',default='poi.db');p.add_argument('--file');p.add_argument('--port',type=int,default=8766);a=p.parse_args()
 if a.command=='serve':serve(a.db,a.port);return
 c=connect(a.db)
 if a.command=='audit':result=audit_artifacts(c)
 elif a.command=='checkpoint':
  if not a.file:p.error('--file required')
  result={'saved':export_checkpoint(c,a.file)}
 else:
  if not a.file:p.error('--file required')
  result={'valid':verify_checkpoint(c,a.file)}
 print(json.dumps(result,indent=2))
 if result.get('valid') is False:raise SystemExit(1)
if __name__=='__main__':main()
