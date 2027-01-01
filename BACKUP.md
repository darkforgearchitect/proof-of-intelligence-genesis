# PoI Encrypted Backups

One encrypted file holds every PoI database in a state directory and all intact evidence in its vault. You can take a backup while other PoI processes keep working.

```powershell
python -m pip install -e ".[trust]"
$dir = "$HOME\.poi-private"
function poi { python -m poi_node.governance_cli --state "$dir\state" @args }

poi backup-keygen --key "$dir\backup.key"                   # once
poi backup --key "$dir\backup.key" --to "E:\poi-backups"
poi backup-verify --key "$dir\backup.key" --file "E:\poi-backups\poi-20260101T120000Z.poibak"
```

**Copy `backup.key` somewhere off this computer now**, such as a password manager. It is one line of text. Without it, no backup can ever be opened. Do not store it with the backups; the command refuses a key kept in the backup or state directory.

## Restore

```powershell
poi restore --key "$dir\backup.key" --file "E:\poi-backups\poi-20260101T120000Z.poibak" --to "$dir\state-restored"
```

`restore` only writes to a new or empty directory, so it cannot damage existing state. Then:

1. **Revoke again any identity revoked after the backup was made.** The restored registry does not know about later revocations. The result lists every identity that is active.
2. Run `recover`, to finish a change that was in progress.
3. Run `check` with your newest signed checkpoint. It fails if the backup is older than the checkpoint, which tells you signed history is missing.

Approvals that were unused in the backup are voided, because they may have been used since. Ask the owner to approve again.

## What is included

| Included | Not included |
|---|---|
| All 12 PoI databases | Private signing keys: copy these separately |
| Every evidence file that still matches its SHA-256 | Evidence files that were altered (listed as `altered_artifacts`) |
| | The meaning-search index `vectors.db`, which rebuilds itself |
| | Anything else in the directory (listed as `skipped`) |

Each backup also audits the copy it made. If the ledger, a signed change or evidence fails that audit, the backup is still written, `ok` is `false` and the exit code is 1. Keep your older backups when that happens.

## Design

- **Consistent:** write locks on all databases are held only while a read view of each is opened, so no change is caught half-copied in a way `recover` cannot finish.
- **Encrypted and authenticated:** AES-256-GCM in 1 MiB chunks, with a fresh key per backup derived by HKDF-SHA256 from the key file and a random salt. A changed, reordered, shortened or extended file is refused.
- **Bounded memory:** files are streamed, so vault size does not affect memory use.
- **Every backup is full.** Nothing is deduplicated between backups, and old ones are never deleted for you.

## Limitations

- The file's size and creation time are visible to anyone who has it.
- Anyone with the backup key can read every backup and create convincing ones.
- Unencrypted database copies exist briefly in the state directory during `backup`, and in your temporary directory during `backup-verify`. If the process is killed they stay behind: delete folders named `.backup-*` or `poi-verify-*`, and any `.partial` file in the backup directory.
- Every change is tested on GitHub's Windows Server machines, not on Windows 11 itself. To check your computer, run [`scripts/windows_check.ps1`](scripts/windows_check.ps1).
