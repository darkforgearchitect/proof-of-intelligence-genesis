"""Share notes and lessons directly between computers you choose. No server and no blockchain.

Each computer has its own key file and gives others a card with its public keys. A share is one file,
encrypted for one computer and signed by the sender; carry it on a USB stick or put it in a shared folder.
What arrives is saved as unverified, under the sender's name, and never replaces your own notes.
"""
from __future__ import annotations
import argparse
import base64
import hashlib
import json
import os
import re
import sqlite3
import sys
import time
import uuid
from pathlib import Path
from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from .memory_service import NAME, MemoryService
from .security_scan import refuse_personal
from .trust import canonical

FORMAT = 'poi-share-v1'
SUFFIX = '.poishare'
SIZE_LIMIT = 16 * 1024 * 1024
NOTE_LIMIT = 2000
RECEIVED = re.compile(r'(From [A-Za-z0-9][A-Za-z0-9._-]*: |Lesson, [^:]*: \(from )')


class ShareError(ValueError):
    """The share is damaged, not for this computer, or not from someone it trusts."""


def _raw(key):
    return key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def fingerprint(card):
    """Six short groups that two people can read to each other."""
    digest = hashlib.sha256(_card(card)).hexdigest()[:24]
    return ' '.join(digest[i:i + 4] for i in range(0, 24, 4))


def _card(card):
    try:
        data = base64.b64decode(card.strip().removeprefix('poi-card:'), altchars=b'-_', validate=True) if card.strip().startswith('poi-card:') else b''
    except ValueError:
        data = b''
    if len(data) != 64:
        raise ShareError('this is not a PoI card; it starts with poi-card: and is one line')
    return data


class Key:
    """The private half: one key that signs and one that opens what others encrypted."""

    def __init__(self, path):
        parts = re.findall(rb'-----BEGIN PRIVATE KEY-----.*?-----END PRIVATE KEY-----', Path(path).read_bytes(), re.DOTALL)
        keys = [serialization.load_pem_private_key(part, None) for part in parts]
        if len(keys) == 2 and isinstance(keys[0], Ed25519PrivateKey) and isinstance(keys[1], X25519PrivateKey):
            self.signer, self.opener = keys
        else:
            raise ShareError('this is not a sharing key; create one with: python -m poi_node.share keygen')

    @staticmethod
    def create(path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'wb') as file:
            for key in (Ed25519PrivateKey.generate(), X25519PrivateKey.generate()):
                file.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        return Key(path)

    @property
    def card(self):
        return 'poi-card:' + base64.urlsafe_b64encode(_raw(self.signer.public_key()) + _raw(self.opener.public_key())).decode()


def _secret(shared, once, receiver):
    # Used for exactly one file, because `once` is new each time; that is why the nonce can be fixed.
    return AESGCM(HKDF(hashes.SHA256(), 32, None, FORMAT.encode() + once + receiver).derive(shared))


def seal(key, card, payload):
    """Sign, then encrypt. The signed part names the receiver, so that nobody can pass it on as if it were meant for them."""
    receiver = _card(card)[32:]
    signed = canonical({**payload, 'format': FORMAT, 'to': card})
    inner = canonical({'signed': signed.decode('utf-8'), 'signature': base64.b64encode(key.signer.sign(signed)).decode()})
    once = X25519PrivateKey.generate()
    public = _raw(once.public_key())
    box = _secret(once.exchange(X25519PublicKey.from_public_bytes(receiver)), public, receiver).encrypt(bytes(12), inner, FORMAT.encode())
    return canonical({'format': FORMAT, 'once': base64.b64encode(public).decode(), 'box': base64.b64encode(box).decode()})


def unseal(key, data, cards):
    """Return (sender's card, payload), or raise. Nothing in the file is used before both checks have passed."""
    try:
        outer = json.loads(data)
        if outer['format'] != FORMAT:
            raise ShareError('unknown format; a newer PoI may be needed')
        once, receiver = base64.b64decode(outer['once'], validate=True), _raw(key.opener.public_key())
        inner = json.loads(_secret(key.opener.exchange(X25519PublicKey.from_public_bytes(once)), once, receiver).decrypt(bytes(12), base64.b64decode(outer['box'], validate=True), FORMAT.encode()))
        signed, signature = inner['signed'].encode('utf-8'), base64.b64decode(inner['signature'], validate=True)
    except InvalidTag:
        raise ShareError('it was changed, or it is not for this computer') from None
    except ShareError:
        raise
    except (KeyError, TypeError, ValueError) as error:
        raise ShareError('it is damaged') from error
    for card in cards:
        try:
            Ed25519PublicKey.from_public_bytes(_card(card)[:32]).verify(signature, signed)
        except InvalidSignature:
            continue
        payload = json.loads(signed)
        if payload.get('format') != FORMAT or payload.get('to') != key.card:
            raise ShareError('it was made for another computer')
        return card, payload
    raise ShareError('the sender is not one of your peers')


class Peers:
    """Computers whose shares are accepted, and how far each exchange has come."""

    def __init__(self, state):
        Path(state).mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(Path(state)/'peers.db'), isolation_level=None, timeout=15)
        self.db.execute('CREATE TABLE IF NOT EXISTS peers(name TEXT PRIMARY KEY, card TEXT NOT NULL UNIQUE, sent INTEGER NOT NULL DEFAULT 0, received INTEGER NOT NULL DEFAULT 0)')

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.db.close()

    def add(self, name, card):
        if not NAME.fullmatch(name):
            raise ShareError('a name has 1 to 64 letters, digits, dots, dashes or underscores')
        _card(card)
        try:
            self.db.execute('INSERT INTO peers(name, card) VALUES(?, ?)', (name, card.strip()))
        except sqlite3.IntegrityError:
            raise ShareError('that name or card is already known; remove it first') from None

    def remove(self, name):
        if self.db.execute('DELETE FROM peers WHERE name=?', (name,)).rowcount == 0:
            raise ShareError(f'no peer {name}')

    def all(self):
        return {name: {'card': card, 'received': received} for name, card, received in self.db.execute('SELECT name, card, received FROM peers ORDER BY name')}

    def next(self, name):
        """A number that only grows, also after an older backup was restored."""
        self.db.execute('UPDATE peers SET sent=MAX(sent+1, ?) WHERE name=?', (time.time_ns() // 1000, name))
        return self.db.execute('SELECT sent FROM peers WHERE name=?', (name,)).fetchone()[0]

    def arrived(self, name, number):
        self.db.execute('UPDATE peers SET received=MAX(received, ?) WHERE name=?', (number, name))


def pick(service, subjects=(), lessons=False, everything=False):
    """Notes to share. Contested and retracted notes, and what came from others, stay here."""
    if not (subjects or lessons or everything):
        raise ShareError('choose what to share: --subject NAME, --lessons or --all')
    own = [row for row in service.notes.current(service.namespace) if row['status'] not in ('contested', 'retracted') and not RECEIVED.match(row['subject'])]
    missing = set(subjects) - {row['subject'] for row in own}
    if missing:
        raise ShareError('no note that can be shared: ' + ', '.join(sorted(missing)))
    chosen = [row for row in own if everything or row['subject'] in subjects or lessons and row['subject'].startswith('Lesson, ')]
    if not chosen:
        raise ShareError('there is nothing to share')
    if len(chosen) > NOTE_LIMIT:
        raise ShareError(f'at most {NOTE_LIMIT} notes fit in one share')
    return [{'subject': row['subject'], 'text': row['content'], 'made_at': row['created_at']} for row in chosen]


def send(key, peers, name, notes, folder):
    known = peers.all()
    if name not in known:
        raise ShareError(f'no peer {name}; add the card of that computer first')
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    number = peers.next(name)
    target = folder/f'{name}-{number}{SUFFIX}'
    data = seal(key, known[name]['card'], {'number': number, 'notes': notes})
    if len(data) > SIZE_LIMIT:
        raise ShareError('too much for one share; choose fewer notes')
    new = target.with_name(target.name + '.' + uuid.uuid4().hex)  # a watching computer never sees half a file
    new.write_bytes(data)
    os.replace(new, target)
    return {'file': str(target), 'for': name, 'subjects': [note['subject'] for note in notes]}


def _subject(name, subject):
    """Say who sent it, and keep it apart from the user's own notes on the same subject."""
    if subject.startswith('Lesson, ') and ': ' in subject:
        area, _, title = subject.partition(': ')
        return f'{area}: (from {name}) {title}'[:200]
    return f'From {name}: {subject}'[:200]


def receive(service, key, peers, paths):
    """Read shares, oldest first. Return {'saved','skipped'}; a bad file never stops the others."""
    known = peers.all()
    names, opened, skipped, saved = {item['card']: name for name, item in known.items()}, [], [], []
    for path in paths:
        try:
            if path.stat().st_size > SIZE_LIMIT:
                raise ShareError('it is too large')
            card, payload = unseal(key, path.read_bytes(), list(names))
            number, notes = payload['number'], payload['notes']
            if not isinstance(number, int) or not 0 < number < (time.time() + 86400) * 1e6 or not isinstance(notes, list) or len(notes) > NOTE_LIMIT or not all(isinstance(note, dict) and isinstance(note.get('subject'), str) and 0 < len(note['subject'].strip()) <= 200 and isinstance(note.get('text'), str) and 0 < len(note['text'].strip()) <= 10000 for note in notes):
                raise ShareError('its contents are not valid')
            refuse_personal(*(text for note in notes for text in (note['subject'], note['text'])))
            opened.append((number, names[card], notes, path))
        except (ShareError, ValueError, OSError, KeyError) as error:
            skipped.append({'file': path.name, 'why': str(error)})
    for number, name, notes, path in sorted(opened, key=lambda item: item[0]):
        if number <= peers.all()[name]['received']:
            skipped.append({'file': path.name, 'why': 'already received, or older than what was received'})
            continue
        fresh = []
        speaker = service.speaking_as(f'peer.{name}'[:64])
        for note in notes:
            kept = speaker.remember(_subject(name, note['subject']), note['text'])
            if not kept.get('already_known'):
                fresh.append({'ref': kept['ref'], 'subject': _subject(name, note['subject'])})
        peers.arrived(name, number)
        saved.append({'from': name, 'file': path.name, 'new': fresh, 'trust': 'unverified'})
    return {'saved': saved, 'skipped': skipped}


def found(places):
    """The share files in these files and folders."""
    paths = []
    for place in map(Path, places):
        if not place.exists():
            raise ShareError(f'{place} does not exist')
        paths += sorted(place.glob('*' + SUFFIX)) if place.is_dir() else [place]
    return paths


def main(argv=None):
    parser = argparse.ArgumentParser(prog='python -m poi_node.share', description='Share memory directly between computers you choose')
    parser.add_argument('--state', default='private-poi-state')
    parser.add_argument('--namespace', default='default')
    commands = parser.add_subparsers(dest='command', required=True)
    for name, text in (('keygen', 'create the key of this computer'), ('card', 'show the card to give to others')):
        commands.add_parser(name, help=text).add_argument('--key', required=True)
    add = commands.add_parser('add', help='accept shares from a computer')
    add.add_argument('name')
    add.add_argument('card')
    commands.add_parser('remove', help='stop accepting shares from a computer').add_argument('name')
    commands.add_parser('peers', help='list the computers whose shares are accepted')
    out = commands.add_parser('send', help='write a share for one computer')
    out.add_argument('name')
    out.add_argument('--key', required=True)
    out.add_argument('--folder', required=True, help='USB stick or shared folder')
    out.add_argument('--subject', action='append', default=[], help='repeat for more notes')
    out.add_argument('--lessons', action='store_true', help='all your lessons')
    out.add_argument('--all', action='store_true', help='every note in this namespace')
    into = commands.add_parser('receive', help='check shares and save what they hold as unverified notes')
    into.add_argument('place', nargs='+', help='share files or folders')
    into.add_argument('--key', required=True)
    into.add_argument('--watch', type=int, metavar='SECONDS', help='keep looking until Ctrl+C')
    args = parser.parse_args(argv)
    show = lambda value: print(json.dumps(value, indent=2), flush=True)
    try:
        if args.command in ('keygen', 'card'):
            if args.command == 'keygen' and Path(args.key).resolve().is_relative_to(Path(args.state).resolve()):
                raise ShareError('keep the key outside the state directory')
            card = (Key.create if args.command == 'keygen' else Key)(args.key).card
            show({'card': card, 'fingerprint': fingerprint(card), 'next': 'Give the card to the other person. Compare the fingerprint by phone or in person.'})
            return 0
        with Peers(args.state) as peers:
            if args.command == 'add':
                peers.add(args.name, args.card)
                show({'added': args.name, 'fingerprint': fingerprint(args.card), 'next': 'Compare this fingerprint with the other person before you trust it.'})
            elif args.command == 'remove':
                peers.remove(args.name)
                show({'removed': args.name})
            elif args.command == 'peers':
                show({name: {'fingerprint': fingerprint(item['card']), 'last_received': item['received'] and time.strftime('%Y-%m-%d %H:%M', time.localtime(item['received'] / 1e6))} for name, item in peers.all().items()})
            else:
                key = Key(args.key)
                with MemoryService(args.state, args.namespace, 'share') as service:
                    if args.command == 'send':
                        show(send(key, peers, args.name, pick(service, args.subject, args.lessons, args.all), args.folder))
                        return 0
                    looked = set()
                    while True:
                        new = [path for path in found(args.place) if (path, path.stat().st_mtime_ns) not in looked]
                        looked |= {(path, path.stat().st_mtime_ns) for path in new}
                        if new or args.watch is None:
                            show(receive(service, key, peers, new))
                        if args.watch is None:
                            return 0
                        time.sleep(max(2, args.watch))
        return 0
    except KeyboardInterrupt:
        return 0
    except (ValueError, OSError, sqlite3.Error) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
