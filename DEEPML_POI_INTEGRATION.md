# DeepML R&D and Persona Genesis Integration

This is an incremental, privacy-first integration of the DeepML Persona Genesis and R&D coordination concepts into Proof of Intelligence Genesis.

## Components

- `poi_node.persona_genesis_bridge`: opt-in import of self-reported questionnaire answers into private SQLite working storage.
- `poi_node.persona_learning`: provenance-labeled preferences, deterministic adaptive follow-up questions, and explicitly consented advisory context.
- `poi_node.deepml_delegation`: read-only R&D specialist routing with suggested local Ollama models.

## Local usage

```python
from poi_node.persona_genesis_bridge import PersonaGenesisBridge
from poi_node.persona_learning import derive_preferences, next_followups
from poi_node.deepml_delegation import delegation_plan

with PersonaGenesisBridge(r"C:\Users\Public\poi-private-example") as bridge:
    entries = bridge.preferences(domain="engineering")
    preferences = derive_preferences(entries, consent=True)
    questions = next_followups(entries, consent=True)

print(delegation_plan("Debug Rails PostgreSQL authentication error"))
```

Use a **user-private directory** instead of the example location for actual data. The example path is illustrative, not a recommended storage location.

## Trust boundaries

1. Questionnaire consent allows local processing only; it is not proof of identity or authority.
2. A self-report is not a verified psychological fact. Adaptive questions are optional and do not diagnose personality.
3. No model is called automatically, and no code is executed by the delegation planner.
4. Existing PoI governed promotion rules remain authoritative for long-term knowledge, requiring independent attestations and owner-signed approval.
5. Do not commit private answers, keys, prompts containing personal data, or private SQLite files.

## Validation

```powershell
python -m unittest discover -s tests -p "test_persona*.py" -v
python -m unittest discover -s tests -v
```

Future work: authenticated consent revocation, profile confidence calibration, privacy-preserving summaries, PoI event-bus integration, and measured multi-model evaluation. None of these are claimed implemented here.
