# PoI Cognitive Mind Research Prototype

Human memory research distinguishes working, episodic, semantic and procedural systems. This motivates separate functional modules, not claims of biological equivalence. The new `CognitiveMind` adds durable episodic events, probabilistic self-assessment (Brier score), and an auditable ethical review gate. Existing `DualMemory`, `ForgedMemoryLedger`, `IntelligentMemory`, and `LearningPlanner` remain separate and are not yet integrated end-to-end.

## Functional mapping

- Working attention: `DualMemory` short-term session store.
- Episodic experience: `CognitiveMind.episode` and `recall_episodes`.
- Semantic knowledge: existing reviewed memory store and immutable forged ledger.
- Procedural expertise: proposed benchmark-tested workflows, not yet implemented.
- Metacognition: confidence/outcome calibration using Brier score; lower is better.
- Conscience-inspired governance: `conscience_check` records a decision and **never** authorizes execution itself.
- Global workspace-inspired integration: future bounded event bus for specialized agents; not implemented.

## Research grounding

- Sridhar et al., *Cognitive neuroscience perspective on memory*, Frontiers in Human Neuroscience (2023), DOI 10.3389/fnhum.2023.1217093.
- Finley, *Expanded taxonomies of human memory*, Frontiers in Cognition (2025), DOI 10.3389/fcogn.2024.1505549.
- Rugg & Renoult, *The Cognitive Neuroscience of Memory Representations*, Neuroscience & Biobehavioral Reviews (2025), DOI 10.1016/j.neubiorev.2025.106417.
- Hambrick et al., *Is the Deliberate Practice View Defensible?*, Frontiers in Psychology (2020), DOI 10.3389/fpsyg.2020.01134.

## Limitations

These are computational analogies, not evidence of sentience, consciousness, human-like subjective experience, or moral agency. Expertise requires measured improvements on held-out tasks, not merely more memories. Ethical decision-making requires human oversight, policy enforcement, and context-specific evaluation. Avoid storing personal conversations or private research without consent. Run tests with `python -m unittest discover -s tests -v`.
