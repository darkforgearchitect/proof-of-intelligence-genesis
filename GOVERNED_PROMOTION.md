# PoI Governed Long-Term Memory v0.5

Promotes, corrects or invalidates claims in the append-only forged ledger only when **all** of these hold:

- at least two distinct active evaluators signed the exact request (distinct by id *and* by key);
- an active identity with the `owner` role signed a single-use, expiring approval of that request's digest;
- every cited evidence artifact is in the private vault and still matches its SHA-256;
- the request still fits the current state: its working memory is unchanged, and its subject has no active claim (promotion) or still has the exact claim it targets (correction, invalidation).

This proves who authorized a change and which bytes they cited. It does **not** prove the claim is true, or that two keys belong to two independent people.

## Requests

| Format | Effect | Extra fields |
|---|---|---|
| `poi-promotion-v1` | store a new claim | `working_id`, `content_sha256` |
| `poi-correction-v1` | replace the active claim | the above, plus `target_id`, `target_hash`, `reason` |
| `poi-invalidation-v1` | retire the active claim | `target_id`, `target_hash`, `reason` |

`target_hash` is the ledger event hash of the claim being replaced, so signatures collected against one claim cannot be used on a later one. A correction appends its invalidation and its replacement in one transaction, and the old claim stays in the history.

```json
{"format": "poi-promotion-v1", "working_id": 1, "namespace": "genesis", "subject": "topic",
 "content_sha256": "<64 hex>", "evidence_sha256": ["<64 hex>"]}
```

`digest = SHA256(canonical(request))`. Evaluators sign `canonical({"payload": request, "decision": "supported", "evaluator_id": id})`. The owner signs the `poi-approval-v1` payload in [RUNTIME_V2.md](RUNTIME_V2.md) with `subject_hash = digest`.

## Crash recovery

Three SQLite files cannot commit together, so a change records its intent first:

| Step | Database | Write |
|---|---|---|
| 1 | `runtime.db` | approval used + `authorized` intent, in one transaction |
| 2 | `forged.db` | events appended in one transaction, idempotent on the request digest |
| 3 | `working.db`, `runtime.db` | memory marked, intent `committed`, claim text cleared from the intent |

After an interruption run `recover`. It re-verifies the signatures before appending, so an identity revoked in between moves the intent to `rejected`. A rejected request is final: observe the claim again to start over. The claim is held in `runtime.db` in plain text between steps 1 and 3.

## Command line (PowerShell)

Keep keys and state outside the repository. `attest` and `approve` need only the request file and a key, so each signer can work on their own machine.

```powershell
python -m pip install -e ".[trust]"
$dir = "$HOME\.poi-private"
function poi { python -m poi_node.governance_cli --state "$dir\state" @args }

# Once per identity. The owner uses --role owner.
poi keygen --key "$dir\owner.pem"
poi enroll --id owner --label Owner --role owner --public-key "PUBLIC_KEY"

# Per claim
poi preserve --file .\results.json
poi observe --namespace genesis --session s1 --subject topic --content 'claim text'
poi request --working-id 1 --evidence SHA256 --out request.json
poi attest --request request.json --id eval-a --key "$dir\eval-a.pem" --out a.json
poi attest --request request.json --id eval-b --key "$dir\eval-b.pem" --out b.json
poi approve --request request.json --id owner --key "$dir\owner.pem" --out approval.json
poi apply --request request.json --approval approval.json --attestation a.json --attestation b.json

# Correct or retire a claim, then attest, approve and apply as above
poi search --question 'words in the claim'
poi history --namespace genesis --subject topic
poi observe --namespace genesis --session s1 --subject topic --content 'corrected text'
poi request-correction --working-id 2 --evidence SHA256 --reason 'new measurement' --out fix.json
poi request-invalidation --namespace genesis --subject topic --evidence SHA256 --reason 'source retracted' --out retire.json

# Operations
poi recover
poi audit
poi checkpoint --id eval-a --key "$dir\eval-a.pem" --node genesis --out checkpoint.json
poi check --file checkpoint.json
poi revoke --id eval-a --reason 'key rotation'
```

To back up and restore this state, see [BACKUP.md](BACKUP.md).

Exit code is 0 on success, 1 when refused or an integrity check fails, 2 for bad usage.

`check` accepts a ledger that has grown since the checkpoint and fails if signed history was truncated or rewritten, including by a rewrite whose own hash chain is valid. That protection only holds if checkpoints are stored somewhere the ledger's administrator cannot change.

## Learning cycle

`LearningCycle.enable_governance(runtime, vault)` returns the `PromotionService` and makes `request_consolidation(approved=True)` fail. With it enabled, `AdaptiveLearningCycle.queue_reviewed_experiment` needs `approval_id` for an owner approval of `experiment_digest(proposal)`. Without it, the earlier boolean prototypes behave as before.

## Upgrading from v0.4

- Identities now have a role, and existing ones become `evaluator`. **Owner approvals fail until you run `set-role --id <owner> --role owner`.**
- `register_approval` raises `PermissionError`, not `InvalidSignature`, for a bad owner signature.
- A public key can be enrolled once, ever. Rotate by revoking and enrolling a new key under a new id.
- Revoking an identity also stops its older checkpoints from verifying; re-sign them with a current key.

## Limitations

- Anyone who can write to the registry can enroll identities. Protect the state directory with OS permissions.
- Code in the same process can still call `DualMemory.consolidate` or the ledger directly. This is a governance record, not a sandbox.
- A request carries the hash of a claim, not its text. Give signers the claim and evidence separately, and have them check the hashes before signing.
- Private keys are unencrypted PEM files, and hardware-backed signing is not implemented.
