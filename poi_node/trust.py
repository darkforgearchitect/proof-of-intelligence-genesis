"""PoI trust primitives: Ed25519 checkpoint signatures, evaluator registry, private artifacts."""
from __future__ import annotations
import base64
import hashlib
import json
import os
import sqlite3
import tempfile
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives import serialization


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode('utf-8')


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


class EvaluatorRegistry:
    """Pinned public keys and human-readable labels; enrollment requires trusted admin."""
    def __init__(self, path):
        self.db = sqlite3.connect(str(path))
        self.db.execute('CREATE TABLE IF NOT EXISTS evaluators (id TEXT PRIMARY KEY, label TEXT NOT NULL, public_key TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1)')
        self.db.commit()

    def enroll(self, evaluator_id, label, public_key_b64):
        if not evaluator_id.strip() or not label.strip():
            raise ValueError('identity and label required')
        Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key_b64,validate=True))
        self.db.execute('INSERT INTO evaluators(id,label,public_key) VALUES(?,?,?)',(evaluator_id,label,public_key_b64))
        self.db.commit()

    def verify(self, document):
        identity = document.get('payload',{}).get('evaluator_id')
        row = self.db.execute('SELECT label,public_key FROM evaluators WHERE id=? AND enabled=1',(identity,)).fetchone()
        return bool(row and document['payload'].get('label') == row[0] and verify_checkpoint(document,row[1]))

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
