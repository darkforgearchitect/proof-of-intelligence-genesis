"""Framework-neutral PoI bridge. Wraps host interactions without taking control of host."""
import sqlite3
from dataclasses import dataclass
from typing import Protocol,Any
from .learning import learn_claim,observe,assess,competence,update_skill,init

@dataclass(frozen=True)
class Interaction:
 agent_id:str
 user_text:str
 assistant_text:str
 task_id:str
 consent:bool=False

class FrameworkAdapter(Protocol):
 def context(self,interaction:Interaction)->dict[str,Any]:...
 def record_feedback(self,agent_id:str,benchmark:str,version:str,passed:bool)->dict[str,Any]:...

class PoIBridge:
 def __init__(self,database='poi-universal.db'):
  self.conn=sqlite3.connect(database,check_same_thread=False)
  init(self.conn)
 def context(self,interaction:Interaction)->dict[str,Any]:
  if not isinstance(interaction.agent_id,str) or not interaction.agent_id.strip() or not isinstance(interaction.task_id,str) or not interaction.task_id.strip():raise ValueError('Agent and task IDs required')
  if type(interaction.consent) is not bool:raise ValueError('Consent must be boolean')
  if not interaction.consent:return {'status':'consent_required','memory_written':False}
  return {'status':'ready','memory_written':False,'agent_id':interaction.agent_id,'task_id':interaction.task_id}
 def propose_knowledge(self,statement:str,consent:bool)->str:
  if type(consent) is not bool or not consent:raise PermissionError('Explicit boolean consent required')
  return learn_claim(self.conn,statement)
 def add_reviewed_evidence(self,claim_id,provider,source_id,source_url,stance,evidence):
  observe(self.conn,claim_id,provider,source_id,source_url,stance,evidence)
  return assess(self.conn,claim_id)
 def knowledge_status(self,claim_id):return assess(self.conn,claim_id)
 def record_feedback(self,agent_id,benchmark,version,passed):
  update_skill(self.conn,agent_id,benchmark,version,passed)
  return competence(self.conn,agent_id,benchmark,version)
 def close(self):self.conn.close()
