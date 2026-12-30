"""PoI learning-cycle coordinator: observation, evidence review, approval and feedback."""
from __future__ import annotations
import hashlib
import uuid
from pathlib import Path
from .dual_memory import DualMemory
from .cognitive_journal import CognitiveJournal
from .cognitive_mind import CognitiveMind
from .intelligent_memory import LearningPlanner
from .persistent_memory import MemoryStore

class LearningCycle:
    def __init__(self, directory):
        root=Path(directory)
        root.mkdir(parents=True,exist_ok=True)
        self.memory=DualMemory(root/'working.db',root/'forged.db')
        self.journal=CognitiveJournal(root/'events.db')
        self.cognition=CognitiveMind(root/'cognition.db')
        self.knowledge=MemoryStore(root/'knowledge.db')
        self.planner=LearningPlanner(self.knowledge)
        self.governance=None
    def enable_governance(self,runtime,vault,minimum_quorum=2):
        """Require signed approvals; the boolean approval prototype is refused from here on."""
        from .governed_promotion import PromotionService  # needs the optional trust extra
        self.governance=PromotionService(self.memory,runtime,vault,minimum_quorum)
        return self.governance
    def close(self):
        self.memory.close();self.journal.__exit__(None,None,None);self.cognition.__exit__(None,None,None);self.knowledge.close()
    def __enter__(self):return self
    def __exit__(self,*_):self.close()
    def observe(self,namespace,session,subject,observation):
        if len(observation)>10000:raise ValueError('observation too long')
        mid=self.memory.remember_short(namespace,session,subject,observation)
        digest=hashlib.sha256(observation.encode()).hexdigest()
        event_id=self.journal.publish(str(uuid.uuid4()),namespace,'observation','received',{'working_id':mid,'subject':subject,'sha256':digest})
        self.cognition.episode(namespace,session,'observation:'+subject,'awaiting verification')
        current=self.memory.recall_long(namespace,subject)
        proposal=self.planner.propose(namespace,subject,'independently verify new observation','verify_claim')
        return {'working_id':mid,'event_id':event_id,'long_term_match':bool(current),'evidence_status':'unverified','knowledge_gap':not bool(current),'proposal':proposal}
    def record_evidence_review(self,namespace,subject,source_ref,reviewer,decision):
        if decision not in ('supported','contested','unverified') or not source_ref.strip() or not reviewer.strip():
            raise ValueError('invalid evidence review')
        return self.journal.publish(str(uuid.uuid4()),namespace,'evaluator','evidence-review',{'subject':subject,'source_ref':source_ref,'reviewer':reviewer,'decision':decision})
    def request_consolidation(self,working_id,reviewer,evidence_ref,approved=False):
        if self.governance is not None:raise PermissionError('governance enabled; use governance.promote with a signed approval')
        if not approved:raise PermissionError('authenticated approval required at host boundary')
        # Prototype flag only; enable_governance replaces it with signature checks.
        return self.memory.consolidate(working_id,reviewer,evidence_ref,approved=True)
    def evaluate(self,namespace,domain,predicted_probability,success):
        self.cognition.evaluate_prediction(namespace,domain,predicted_probability,success)
        result=self.cognition.calibration(namespace,domain)
        self.journal.publish(str(uuid.uuid4()),namespace,'metacognition','benchmark-feedback',{'domain':domain,'success':success,'brier_score':result['brier_score']})
        return result
