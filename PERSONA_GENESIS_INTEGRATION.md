# DeepML Persona Genesis + Proof of Intelligence

This experimental bridge imports consented, self-reported questionnaire answers from DeepML Persona Genesis v0.8 into a separate **private local SQLite working store**. It does not infer personality traits, impersonate the owner, authenticate a user, or promote questionnaire answers into PoI's governed long-term memory.

## Windows PowerShell

```powershell
python -m pip install -e .
python -m unittest tests.test_persona_genesis_bridge -v
```

Example (run from the repository root):

```python
from pathlib import Path
from poi_node.persona_genesis_bridge import PersonaGenesisBridge

questionnaire = Path.home() / "deepml-private" / "persona_private.json"
with PersonaGenesisBridge(Path.home() / ".poi-private" / "persona") as bridge:
    print(bridge.import_questionnaire(questionnaire, consent=True))
    print(bridge.preferences(domain="engineering"))
```

The `persona_questions.json` bank must be beside `persona_private.json`. The imported source must also have `consent: true`. Keep both files and the private database outside Git; do not add them to public artifacts, logs, model prompts, or CI. The database is plaintext; protect it with Windows filesystem permissions and encrypted storage. `forget()` removes working records but is not secure erasure of backups or disk history.

## Architecture and governance

1. Questionnaire: optional self-report; answers can be revised or withdrawn.
2. Bridge: stores answer, question, domain, and a SHA-256 digest in private working memory.
3. Behavioral profile: **future work**; any inference must be labeled as inferred, not as an owner statement.
4. PoI long-term memory: use the existing governed promotion service, with independent evaluator signatures, evidence artifact hashes, and an authenticated owner approval. Never treat this bridge's `consent=True` argument as such an approval.
5. Master Overlord: may use explicitly shared preferences to improve recommendations, but cannot claim to be the owner or exercise owner signing authority.

## Known limitations

- This bridge is an opt-in importer, not a complete integration with PoI's `DualMemory` or runtime event loop.
- SHA-256 detects content changes but is not a signature or proof of truth.
- Private questionnaire data remains sensitive; no automatic remote synchronization.
- No model training, adaptive questions, persona scoring, or automatic promotion is performed.
