"""Example host application: explicit consent and feedback."""
from poi_node.universal import PoIBridge,Interaction
bridge=PoIBridge(':memory:')
interaction=Interaction(agent_id='local-assistant',user_text='Explain the research process',assistant_text='Research requires evidence and review.',task_id='demo-001',consent=True)
print(bridge.context(interaction))
claim=bridge.propose_knowledge('A falsifiable research claim awaiting verification',consent=True)
print(bridge.knowledge_status(claim))
print(bridge.record_feedback('local-assistant','human-reviewed-task','v1',True))
bridge.close()
