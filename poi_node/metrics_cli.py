import argparse,json,sqlite3,uuid
from .intelligence_metrics import init,add,report,DOMAINS

def main():
 p=argparse.ArgumentParser();p.add_argument('command',choices=['record','report']);p.add_argument('--db',default='poi-metrics.db');p.add_argument('--agent',required=True);p.add_argument('--domain',choices=DOMAINS);p.add_argument('--benchmark');p.add_argument('--version',default='v1');p.add_argument('--split',choices=['held_out','development'],default='held_out');p.add_argument('--score',type=float);p.add_argument('--samples',type=int);p.add_argument('--evidence-hash');p.add_argument('--reviewer');p.add_argument('--contamination',choices=['cleared','suspected','unknown'],default='unknown');a=p.parse_args()
 c=sqlite3.connect(a.db);init(c)
 if a.command=='record':
  if not all([a.domain,a.benchmark,a.score is not None,a.samples,a.evidence_hash,a.reviewer]):p.error('record requires domain, benchmark, score, samples, evidence-hash, reviewer')
  add(c,entry_id=uuid.uuid4().hex,agent_id=a.agent,domain=a.domain,benchmark_id=a.benchmark,benchmark_version=a.version,split=a.split,score=a.score,sample_count=a.samples,evidence_hash=a.evidence_hash,reviewer_id=a.reviewer,contamination_status=a.contamination)
  result={'recorded':True}
 else:result=report(c,a.agent)
 print(json.dumps(result,indent=2))
if __name__=='__main__':main()
