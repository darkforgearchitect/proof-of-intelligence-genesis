"""Deterministic cooperative cognitive workspace; no autonomous external execution."""
from __future__ import annotations
from dataclasses import dataclass
from collections import deque
from typing import Callable

@dataclass(frozen=True)
class Thought:
    source: str
    topic: str
    text: str
    priority: int = 5
    evidence_ref: str = ''

class CognitiveWorkspace:
    def __init__(self, capacity: int = 128, max_rounds: int = 4):
        if not 1 <= capacity <= 10000 or not 1 <= max_rounds <= 32:
            raise ValueError('invalid resource limits')
        self.capacity=capacity
        self.max_rounds=max_rounds
        self.queue=deque()
        self.modules: dict[str,Callable[[Thought],Thought|None]]={}
        self.history: list[Thought]=[]

    def register(self,name: str,handler: Callable[[Thought],Thought|None]):
        if not name or name in self.modules or not callable(handler):
            raise ValueError('unique module name and callable required')
        self.modules[name]=handler

    def publish(self,thought: Thought):
        if not isinstance(thought,Thought) or not 0<=thought.priority<=10:
            raise ValueError('invalid thought')
        if len(self.queue)>=self.capacity:
            raise OverflowError('workspace capacity reached')
        self.queue.append(thought)

    def cycle(self) -> list[Thought]:
        """Process bounded rounds; returned outputs are informational, never commands."""
        produced=[]
        for _ in range(self.max_rounds):
            if not self.queue:break
            batch=sorted(self.queue,key=lambda t:-t.priority)
            self.queue.clear()
            for thought in batch:
                self.history.append(thought)
                for name,handler in self.modules.items():
                    if name==thought.source:continue
                    reply=handler(thought)
                    if reply is None:continue
                    if not isinstance(reply,Thought):raise TypeError('module must return Thought or None')
                    produced.append(reply)
                    if len(self.queue)<self.capacity:self.queue.append(reply)
        return produced

class EvidenceGate:
    def __call__(self,thought: Thought) -> Thought|None:
        if thought.source=='evidence-gate':return None
        if not thought.evidence_ref:
            return Thought('evidence-gate',thought.topic,'Unverified: independent evidence required',9)
        return None
