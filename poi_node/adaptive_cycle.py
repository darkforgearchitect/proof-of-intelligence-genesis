"""Integrates PoI learning-cycle state with regression analysis and recovery proposals."""
from pathlib import Path
from .learning_cycle import LearningCycle
from .regression_supervisor import RegressionSupervisor

class AdaptiveLearningCycle:
    def __init__(self, directory):
        root=Path(directory)
        root.mkdir(parents=True,exist_ok=True)
        self.cycle=LearningCycle(root)
        self.supervisor=RegressionSupervisor(root/'regressions.db')
    def __enter__(self):return self
    def __exit__(self,*_):
        self.supervisor.__exit__(None,None,None)
        self.cycle.close()
    def observe(self,*args,**kwargs):return self.cycle.observe(*args,**kwargs)
    def benchmark(self,agent,domain,revision,benchmark_id,score,evidence_ref,held_out=True):
        return self.supervisor.record(agent,domain,revision,benchmark_id,score,evidence_ref,held_out)
    def analyze_and_plan(self,agent,domain,baseline,candidate):
        recovery=self.supervisor.propose_recovery(agent,domain,baseline,candidate)
        if not recovery['created']:
            return {'recovery':recovery,'proposal':None,'historical_knowledge':None}
        # Previous known long-term knowledge is a retrieval hint, not automatically trusted.
        historical=self.cycle.memory.recall_long(agent,domain)
        proposal=self.cycle.planner.propose(agent,domain,f'Investigate regression from {baseline} to {candidate}; retest on held-out benchmarks','benchmark')
        self.cycle.journal.publish(f'regression-{recovery["proposal_id"]}-{agent}-{domain}',agent,'regression-supervisor','regression',{'baseline':baseline,'candidate':candidate,'proposal_id':recovery['proposal_id']})
        return {'recovery':recovery,'proposal':proposal,'historical_knowledge':historical}
    def queue_reviewed_experiment(self,proposal,authenticated_owner=False,approval_id=None):
        """With governance enabled, needs an owner approval signed over experiment_digest(proposal)."""
        if self.cycle.governance is not None:
            return self.cycle.governance.queue_experiment(self.cycle.planner,proposal,approval_id)
        if authenticated_owner is not True:raise PermissionError('authenticated owner approval required')
        return self.cycle.planner.approve_and_queue(proposal,owner_approved=True)
    def preserve_reviewed_improvement(self,working_id,reviewer,evidence_ref,authenticated_owner=False):
        if authenticated_owner is not True:raise PermissionError('authenticated owner approval required')
        return self.cycle.request_consolidation(working_id,reviewer,evidence_ref,approved=True)
