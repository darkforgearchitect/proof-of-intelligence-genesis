# Sharing between computers

Send notes and lessons directly to computers you choose, by USB stick or shared folder. There is no server, account or blockchain, and PoI opens no network port.

Once on each computer, with a key file outside the state directory:

```powershell
python -m pip install -e ".[trust]"
python -m poi_node.share keygen --key "$HOME\.poi-private\share.key"
```

Give the printed card to the other person, add theirs, and compare the fingerprints by phone or in person:

```powershell
python -m poi_node.share --state "$HOME\.poi-private\state" add lab "poi-card:..."
```

Then send and receive:

```powershell
python -m poi_node.share --state "$HOME\.poi-private\state" send lab --key "$HOME\.poi-private\share.key" --folder "E:\share" --lessons
python -m poi_node.share --state "$HOME\.poi-private\state" receive "E:\share" --key "$HOME\.poi-private\share.key"
```

Choose with `--subject NAME` (repeatable), `--lessons` or `--all`. The result lists every subject that was included. `receive --watch 60` keeps looking.

## What the receiver gets

- **Everything is saved as unverified**, whatever it was on the other computer. Review or sign it yourself.
- Notes are named `From desk: ...`, so they never replace yours. Lessons carry `(from desk)` and appear in the lounge guides.
- Contested and retracted notes, signed ledger entries, messages and notes received from others are not sent.

## Protection

Each file is signed with Ed25519, names its receiver inside the signed part, and is encrypted for that one computer (X25519, HKDF-SHA256, AES-256-GCM). Changed files, files for someone else, unknown senders, and repeated or older files are refused.

It does not hide who sends to whom or how much, and it cannot take back what was sent. Anyone with your key file can sign as you and read what was sent to you: remove that peer everywhere and create a new key. A peer you accept can still send wrong or misleading notes.
