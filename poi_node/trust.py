"""PoI trust primitives: Ed25519 checkpoint signatures, evaluator registry, private artifacts."""
from __future__ import annotations
import base64
import hashlib
import json
import os
import sqlite3
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives import serialization


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode('utf-8')


@contextmanager
def transaction(db):
    """BEGIN IMMEDIATE ... COMMIT, rolling back on any failure (autocommit connections)."""
    db.execute('BEGIN IMMEDIATE')
    try:
        yield
        db.execute('COMMIT')
    except BaseException:
        if db.in_transaction:
            db.execute('ROLLBACK')
        raise


def create_signing_key(path):
    """Create a private signing key once, mode 0600 where supported; never commit it."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    key = Ed25519PrivateKey.generate()
    data = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'wb') as out:
        out.write(data)
    return base64.b64encode(key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode()


def load_private_key(path):
    key = serialization.load_pem_private_key(Path(path).read_bytes(), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise TypeError('expected Ed25519 key')
    return key


def sign_checkpoint(ledger, private_key, node_id, evaluator_id, label):
    state = ledger.verify()
    if not state['ok']:
        raise ValueError('ledger integrity failed')
    payload = {'format':'poi-checkpoint-v1', 'node_id':node_id, 'evaluator_id':evaluator_id,
               'label':label, 'entries':state['entries'], 'head':state['head']}
    signature = private_key.sign(canonical(payload))
    return {'payload':payload,'signature':base64.b64encode(signature).decode('ascii')}


def verify_checkpoint(document, public_key_b64, expected_node_id=None):
    try:
        payload = document['payload']
        if payload['format'] != 'poi-checkpoint-v1':
            return False
        if expected_node_id is not None and payload['node_id'] != expected_node_id:
            return False
        pub = Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key_b64,validate=True))
        pub.verify(base64.b64decode(document['signature'],validate=True), canonical(payload))
        return True
    except (ValueError,KeyError,TypeError):
        return False
    except Exception:
        return False


def checkpoint_matches_ledger(document, ledger):
    """True when the ledger still contains the exact history the checkpoint signed.

    Growth after the checkpoint is allowed; truncation or rewriting is not. The
    signature is a separate question: check it with EvaluatorRegistry.verify.
    """
    try:
        entries, head = document['payload']['entries'], document['payload']['head']
    except (KeyError, TypeError):
        return False
    if type(entries) is not int or entries < 0 or not ledger.verify()['ok']:
        return False
    return ledger.head_at(entries) == head


ROLES = ('owner', 'evaluator')


@dataclass(frozen=True)
class Identity:
    id: str
    label: str
    role: str
    public_key: bytes

    def verify(self, signature_b64, message):
        """Return whether this identity signed message; never raises on bad input."""
        try:
            Ed25519PublicKey.from_public_bytes(self.public_key).verify(base64.b64decode(signature_b64, validate=True), message)
            return True
        except (InvalidSignature, ValueError, TypeError):
            return False


class EvaluatorRegistry:
    """Pinned public keys, labels and roles; enrollment requires trusted admin."""
    def __init__(self, path):
        self.db = sqlite3.connect(str(path), isolation_level=None, timeout=15)
        self.db.execute('CREATE TABLE IF NOT EXISTS evaluators (id TEXT PRIMARY KEY, label TEXT NOT NULL, public_key TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1)')
        self._migrate()

    def _migrate(self):
        """Add role/revocation columns to v0.4 databases. Old rows become evaluators (fail closed)."""
        additions = {'role': "TEXT NOT NULL DEFAULT 'evaluator'", 'revoked_at': 'INTEGER', 'revocation_reason': 'TEXT'}
        def missing():
            present = {row[1] for row in self.db.execute('PRAGMA table_info(evaluators)')}
            return [name for name in additions if name not in present]
        if not missing():
            return
        with transaction(self.db):
            for name in missing():
                self.db.execute(f'ALTER TABLE evaluators ADD COLUMN {name} {additions[name]}')

    def enroll(self, evaluator_id, label, public_key_b64, role='evaluator'):
        if not evaluator_id.strip() or not label.strip():
            raise ValueError('identity and label required')
        if role not in ROLES:
            raise ValueError('role must be owner or evaluator')
        raw = base64.b64decode(public_key_b64,validate=True)
        Ed25519PublicKey.from_public_bytes(raw)
        with transaction(self.db):
            # Revoked keys count too: a compromised key must not return under a new name.
            if any(base64.b64decode(row[0]) == raw for row in self.db.execute('SELECT public_key FROM evaluators')):
                raise ValueError('public key already enrolled')
            self.db.execute('INSERT INTO evaluators(id,label,public_key,role) VALUES(?,?,?,?)',(evaluator_id,label,base64.b64encode(raw).decode('ascii'),role))

    def set_role(self, evaluator_id, role):
        """Trusted-admin operation, e.g. to grant ownership to an identity migrated from v0.4."""
        if role not in ROLES:
            raise ValueError('role must be owner or evaluator')
        if self.db.execute('UPDATE evaluators SET role=? WHERE id=? AND enabled=1',(role,evaluator_id)).rowcount != 1:
            raise KeyError(evaluator_id)

    def revoke(self, evaluator_id, reason):
        """Permanently disable an identity. Rotate a key by revoking and enrolling a new id."""
        if not reason.strip():
            raise ValueError('revocation reason required')
        if self.db.execute('UPDATE evaluators SET enabled=0,revoked_at=?,revocation_reason=? WHERE id=? AND enabled=1',(int(time.time()),reason,evaluator_id)).rowcount != 1:
            raise KeyError(evaluator_id)

    def active(self, evaluator_id, role=None):
        """Return the enabled Identity, or None if unknown, revoked or in another role."""
        if not isinstance(evaluator_id, str):
            return None
        row = self.db.execute('SELECT id,label,role,public_key FROM evaluators WHERE id=? AND enabled=1',(evaluator_id,)).fetchone()
        if row is None or (role is not None and row[2] != role):
            return None
        return Identity(row[0],row[1],row[2],base64.b64decode(row[3]))

    def identities(self):
        columns = ('id','label','role','enabled','public_key','revoked_at','revocation_reason')
        return [dict(zip(columns,row)) for row in self.db.execute('SELECT '+','.join(columns)+' FROM evaluators ORDER BY id')]

    def verify(self, document):
        payload = document.get('payload',{})
        identity = self.active(payload.get('evaluator_id'))
        return bool(identity and payload.get('label') == identity.label
                    and verify_checkpoint(document,base64.b64encode(identity.public_key).decode('ascii')))

    def close(self):
        self.db.close()


class ArtifactVault:
    """Local content-addressed private file store; database stores metadata only."""
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True,exist_ok=True,mode=0o700)
        try:
            os.chmod(self.root,0o700)
        except OSError:
            pass

    def preserve(self, source):
        source = Path(source)
        if not source.is_file() or source.is_symlink():
            raise ValueError('source must be a regular non-symlink file')
        digest = hashlib.sha256()
        fd, temp = tempfile.mkstemp(dir=self.root, prefix='.incoming-')
        try:
            with os.fdopen(fd,'wb') as out, source.open('rb') as inp:
                while chunk := inp.read(1024*1024):
                    digest.update(chunk)
                    out.write(chunk)
                out.flush()
                os.fsync(out.fileno())
            destination = self.root / digest.hexdigest()
            if destination.exists():
                Path(temp).unlink()
            else:
                os.replace(temp,destination)
                os.chmod(destination,0o600)
            return {'sha256':digest.hexdigest(),'size':destination.stat().st_size}
        finally:
            if Path(temp).exists():
                Path(temp).unlink()

    def verify(self, digest):
        if len(digest)!=64 or any(c not in '0123456789abcdef' for c in digest):
            return False
        path = self.root / digest
        if not path.is_file() or path.is_symlink():
            return False
        h = hashlib.sha256()
        with path.open('rb') as f:
            while chunk := f.read(1024*1024):
                h.update(chunk)
        return h.hexdigest() == digest
