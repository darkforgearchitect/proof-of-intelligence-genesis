import argparse,json,sqlite3
from .mind import init,queue,next_task,finish,decide

def main():
 p=argparse.ArgumentParser();p.add_argument('command',choices=['init','queue','tick','finish','review']);p.add_argument('--db',default='mind.db');p.add_argument('--kind',choices=['research','review','benchmark']);p.add_argument('--subject');p.add_argument('--priority',type=int,default=5);p.add_argument('--task');p.add_argument('--notes');p.add_argument('--decision',choices=['proposed','approved','rejected']);p.add_argument('--reviewer');a=p.parse_args()
 c=sqlite3.connect(a.db,isolation_level=None,timeout=10);init(c)
 if a.command=='init':result={'initialized':a.db}
 elif a.command=='queue':
  if not a.kind or not a.subject:p.error('--kind and --subject required')
  result={'task_id':queue(c,a.kind,a.subject,a.priority)}
 elif a.command=='tick':result=next_task(c) or {'status':'idle'}
 elif a.command=='finish':
  if not a.task or not a.notes:p.error('--task and --notes required')
  finish(c,a.task,a.notes);result={'status':'done'}
 else:
  if not a.subject or not a.decision or not a.reviewer or not a.notes:p.error('--subject, --decision, --reviewer and --notes required')
  result=decide(c,a.subject,a.decision,a.reviewer,a.notes)
 print(json.dumps(result,indent=2))
if __name__=='__main__':main()
