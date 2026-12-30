# PoI Trust and Artifact Preservation

Install optional crypto dependency: `python -m pip install -e '.[trust]'`.

## Signed independent checkpoint

```python
import json
from pathlib import Path
from poi_node.forged_memory import ForgedMemoryLedger
from poi_node.trust import create_signing_key, load_private_key, sign_checkpoint

# Generate only once; keep private keys OUTSIDE the repository and backed up securely.
key_path = Path.home() / '.poi-private' / 'signing.pem'
if not key_path.exists():
    print('PIN THIS PUBLIC KEY IN A SEPARATE TRUSTED REGISTRY:',create_signing_key(key_path))
with ForgedMemoryLedger('poi-ledger.db') as ledger:
    checkpoint=sign_checkpoint(ledger,load_private_key(key_path),'genesis','evaluator-001','Independent Reviewer')
Path('checkpoint-public.json').write_text(json.dumps(checkpoint,indent=2))
```

Publish `checkpoint-public.json` to an **independently administered** immutable/versioned destination, and independently pin the evaluator public key. This module produces signed checkpoints; it does **not** automatically publish or anchor them externally. `EvaluatorRegistry.verify` checks the signature and `checkpoint_matches_ledger` checks that the signed history is still intact; neither establishes truth of claims. `EvaluatorRegistry` binds labels to public keys only after a trusted administrator enrolls them. Labels alone do not authenticate humans; protect key custody and enrollment access.

## Private artifact vault

`ArtifactVault('/secure/outside-repository/artifacts').preserve('/path/to/evidence')` copies bytes into a restricted, content-addressed local directory and returns SHA-256/size metadata. It does **not** encrypt at rest. Use OS disk encryption and restricted access; [BACKUP.md](BACKUP.md) covers encrypted backups of the vault and databases. Never upload sensitive research artifacts or keys to GitHub. Public commits may contain only non-sensitive hashes and approved redacted descriptions.

## Limitations

Hardware-backed signing, trusted timestamping, automatic remote anchoring, encryption at rest, retention policy and independent evaluator onboarding are not yet implemented. Restrict database and signing-key filesystem access. Do not treat an evaluator name or citation as independently verified evidence.
