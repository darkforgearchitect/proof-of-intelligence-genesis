"""Encrypted, verifiable backups of a PoI state directory.

A backup is one file: a gzipped tar encrypted with AES-256-GCM in 1 MiB chunks. Every chunk's
nonce holds its position and whether it is the last, so an edited, reordered, shortened or
extended file fails to open. The key is random and never stored in the backup.
"""
from __future__ import annotations
import base64
import binascii
import gzip
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import sqlite3
import tarfile
import tempfile
import time
import zlib
from contextlib import ExitStack, closing, contextmanager
from pathlib import Path
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from .dashboard_state import SOURCES
from .forged_memory import ForgedMemoryLedger, connect_read_only
from .governed_promotion import audit_changes

MAGIC = b'POIBAK1\n'
SALT = 32
KEY_ID = 8
CHUNK = 1024 * 1024
TAG = 16
KEY_PREFIX = 'poi-backup-key-v1:'
VAULT = 'private-artifacts'
MANIFEST = 'manifest.json'
# Runtime, then ledger, then working: the order PromotionService takes its locks in.
DATABASES = tuple(SOURCES[name] for name in ('governance', 'ledger', 'working', 'identities', 'journal', 'cognition', 'knowledge', 'regressions', 'observer')) + ('personas.db', 'languages.db', 'peers.db', 'workshop.db')
DERIVED = 'vectors.db'  # search index, rebuilt on demand
ARTIFACT = re.compile(r'[0-9a-f]{64}')


class BackupError(ValueError):
    """The backup, key or destination cannot be used."""


def create_backup_key(path):
    """Create a random key file once. Without it no backup can be opened."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    key = secrets.token_bytes(32)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w', encoding='ascii') as out:
        out.write(KEY_PREFIX + base64.urlsafe_b64encode(key).decode('ascii') + '\n')
    return _key_id(key).hex()


def load_backup_key(path):
    text = Path(path).read_text(encoding='utf-8-sig').strip()
    try:
        key = base64.b64decode(text.removeprefix(KEY_PREFIX), altchars=b'-_', validate=True)
    except (binascii.Error, ValueError):
        key = b''
    if not text.startswith(KEY_PREFIX) or len(key) != 32:
        raise BackupError('not a PoI backup key file')
    return key


def _key_id(key):
    return hashlib.sha256(b'poi-backup-key-id' + key).digest()[:KEY_ID]


def _cipher(key, header):
    salt = header[len(MAGIC):len(MAGIC) + SALT]
    return AESGCM(HKDF(hashes.SHA256(), 32, salt, b'poi-backup-v1').derive(key))


def _nonce(index, last):
    # Never repeats: every backup derives its own cipher key from a fresh random salt.
    return index.to_bytes(11, 'big') + bytes([last])


class _Encryptor(io.RawIOBase):
    """Write-only stream; finish() seals the last chunk, and nothing opens without it."""

    def __init__(self, out, key):
        self._out = out
        self._header = MAGIC + secrets.token_bytes(SALT) + _key_id(key)
        self._cipher = _cipher(key, self._header)
        self._buffer = bytearray()
        self._index = 0
        out.write(self._header)

    def writable(self):
        return True

    def write(self, data):
        self._buffer += data
        while len(self._buffer) > CHUNK:
            self._seal(bytes(self._buffer[:CHUNK]), False)
            del self._buffer[:CHUNK]
        return len(data)

    def finish(self):
        self._seal(bytes(self._buffer), True)

    def _seal(self, chunk, last):
        self._out.write(self._cipher.encrypt(_nonce(self._index, last), chunk, self._header))
        self._index += 1


class _Decryptor(io.RawIOBase):
    """Read-only stream that releases only authenticated bytes."""

    def __init__(self, source, key):
        self._source = source
        self._header = source.read(len(MAGIC) + SALT + KEY_ID)
        if len(self._header) != len(MAGIC) + SALT + KEY_ID or not self._header.startswith(MAGIC):
            raise BackupError('not a PoI backup file')
        if self._header[-KEY_ID:] != _key_id(key):
            raise BackupError('this key does not open this backup')
        self._cipher = _cipher(key, self._header)
        self._next = source.read(CHUNK + TAG)
        self._index = 0
        self._plain = memoryview(b'')

    def readable(self):
        return True

    def readinto(self, target):
        while not self._plain and self._next is not None:
            sealed, following = self._next, self._source.read(CHUNK + TAG)
            try:
                self._plain = memoryview(self._cipher.decrypt(_nonce(self._index, not following), sealed, self._header))
            except InvalidTag:
                raise BackupError('backup is damaged, incomplete or altered') from None
            self._index += 1
            self._next = following or None
        count = min(len(target), len(self._plain))
        target[:count] = self._plain[:count]
        self._plain = self._plain[count:]
        return count


class _Hashing:
    """Digest a file while tar copies it, so evidence is read once."""

    def __init__(self, source):
        self._source, self.digest = source, hashlib.sha256()

    def read(self, size=-1):
        data = self._source.read(size)
        self.digest.update(data)
        return data


class _Checked:
    """Stands in for ArtifactVault with files that have already been hashed."""

    def __init__(self, digests):
        self.verify = digests.__contains__


def _open_existing(path):
    return sqlite3.connect(path.resolve().as_uri() + '?mode=rw', uri=True, isolation_level=None, timeout=30)


@contextmanager
def _pinned(root):
    """Read views of every database, all taken at one moment.

    Write locks on all of them are held only while the views open, so a change that spans
    several databases is either wholly in the backup or recoverable from it.
    """
    with ExitStack() as stack:
        lockers, views = {}, {}
        for name in DATABASES:
            if (root/name).is_file():
                lockers[name] = stack.enter_context(closing(_open_existing(root/name)))
        for db in lockers.values():
            db.execute('BEGIN IMMEDIATE')
        for name in lockers:
            views[name] = stack.enter_context(closing(connect_read_only(root/name)))
            views[name].execute('BEGIN')
            views[name].execute('SELECT COUNT(*) FROM sqlite_master').fetchone()
        for db in lockers.values():
            db.execute('ROLLBACK')
        yield views


def _copy(view, target):
    with closing(sqlite3.connect(target, isolation_level=None)) as copy:
        view.backup(copy)
        copy.execute('PRAGMA journal_mode=DELETE')  # one self-contained file
        if copy.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
            raise BackupError(f'{target.name} is corrupt')


def _audit(root, digests):
    """Check ledger, signed changes and evidence in a directory of copied databases."""
    path = root/SOURCES['ledger']
    if not path.is_file():
        return {'ok': True, 'ledger': None, 'changes': 0, 'failures': []}
    with ForgedMemoryLedger(path, read_only=True) as ledger:
        runtime = root/SOURCES['governance']
        if runtime.is_file():
            with closing(connect_read_only(runtime)) as db:
                return audit_changes(db, ledger, _Checked(digests))
        state = ledger.verify()
        return {'ok': state['ok'], 'ledger': state, 'changes': 0, 'failures': []}


def _add(archive, name, size, source):
    member = tarfile.TarInfo(name)
    member.size, member.mode = size, 0o600
    archive.addfile(member, source)


def _skipped(root):
    known = {name + suffix for name in (*DATABASES, DERIVED) for suffix in ('', '-wal', '-shm', '-journal')} | {VAULT, 'tuning.json'}  # measured again on another computer
    return sorted(entry.name for entry in root.iterdir() if entry.name not in known)


def create_backup(state, key_path, directory):
    """Write one encrypted backup into directory, while other processes keep working."""
    root, directory, key_path = Path(state).resolve(), Path(directory).resolve(), Path(key_path).resolve()
    if not any((root/name).is_file() for name in DATABASES):
        raise BackupError(f'no PoI databases in {root}')
    if directory.is_relative_to(root):
        raise BackupError('keep backups outside the state directory')
    if key_path.is_relative_to(root) or key_path.is_relative_to(directory):
        raise BackupError('keep the backup key outside the state and backup directories')
    key = load_backup_key(key_path)
    directory.mkdir(parents=True, exist_ok=True)
    created = int(time.time())
    target = directory/time.strftime('poi-%Y%m%dT%H%M%SZ.poibak', time.gmtime(created))
    partial = target.with_suffix('.partial')
    skipped = _skipped(root)
    # The unencrypted copies stay beside the originals, never in the backup directory.
    with tempfile.TemporaryDirectory(dir=root, prefix='.backup-') as temp, partial.open('xb') as out:
        copies = Path(temp)
        try:
            with _pinned(root) as views:
                names = sorted(views)
                for name in names:
                    _copy(views[name], copies/name)
            encryptor = _Encryptor(out, key)
            with gzip.GzipFile('', 'wb', 6, encryptor) as packed, tarfile.open(fileobj=packed, mode='w|') as archive:
                for name in names:
                    with (copies/name).open('rb') as source:
                        _add(archive, name, (copies/name).stat().st_size, source)
                intact, altered = _add_artifacts(archive, root/VAULT)
                audit = _audit(copies, intact)
                manifest = {'format': 'poi-backup-v1', 'created_at': created, 'databases': names, 'artifacts': len(intact),
                            'altered_artifacts': altered, 'skipped': skipped, 'audit': audit}
                data = json.dumps(manifest).encode('utf-8')
                _add(archive, MANIFEST, len(data), io.BytesIO(data))
            encryptor.finish()
            out.flush()
            os.fsync(out.fileno())
            size = out.tell()
            out.close()
            if target.exists():
                raise BackupError(f'{target} already exists')
            os.rename(partial, target)
        except BaseException:
            out.close()
            partial.unlink(missing_ok=True)
            raise
    return {**_report(manifest), 'file': str(target), 'size': size, 'skipped': skipped}


def _add_artifacts(archive, vault):
    """Archive every intact evidence file; report, and leave out, any that no longer match their name."""
    intact, altered = set(), []
    for path in sorted(vault.iterdir()) if vault.is_dir() else ():
        if not ARTIFACT.fullmatch(path.name):
            continue
        if path.is_symlink() or not path.is_file():
            altered.append(path.name)
            continue
        with path.open('rb') as source:
            hashing = _Hashing(source)
            _add(archive, f'{VAULT}/{path.name}', os.fstat(source.fileno()).st_size, hashing)
        if hashing.digest.hexdigest() == path.name:
            intact.add(path.name)
        else:
            altered.append(path.name)
    return intact, altered


def _report(manifest):
    audit = manifest['audit']
    ledger = audit['ledger'] or {}
    return {'ok': audit['ok'] and not manifest['altered_artifacts'], 'created_at': manifest['created_at'], 'databases': manifest['databases'],
            'artifacts': manifest['artifacts'], 'altered_artifacts': manifest['altered_artifacts'],
            'ledger': {name: ledger[name] for name in ('entries', 'head') if name in ledger}, 'changes': audit['changes'], 'failures': audit['failures']}


def _unpack(file, key, root):
    """Extract into an empty directory, then check the result against its own manifest."""
    seen, intact, altered, manifest = set(), set(), [], None
    with Path(file).open('rb') as source:
        plain = io.BufferedReader(_Decryptor(source, key), CHUNK)
        try:
            with gzip.GzipFile(fileobj=plain, mode='rb') as packed, tarfile.open(fileobj=packed, mode='r|') as archive:
                for member in archive:
                    digest = member.name.removeprefix(VAULT + '/')
                    evidence = member.name == f'{VAULT}/{digest}' and ARTIFACT.fullmatch(digest)
                    if not member.isreg() or member.name in seen or not (evidence or member.name in DATABASES or member.name == MANIFEST):
                        raise BackupError(f'unexpected entry in backup: {member.name!r}')
                    seen.add(member.name)
                    content = _Hashing(archive.extractfile(member))
                    if member.name == MANIFEST:
                        manifest = json.loads(content.read())
                        continue
                    path = root/member.name
                    path.parent.mkdir(mode=0o700, exist_ok=True)
                    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0), 0o600), 'wb') as out:
                        shutil.copyfileobj(content, out, CHUNK)
                        out.flush()
                        os.fsync(out.fileno())
                    if evidence:
                        intact.add(digest) if content.digest.hexdigest() == digest else altered.append(digest)
            while plain.read(CHUNK):  # reach the final chunk, which proves nothing is missing
                pass
        except (tarfile.TarError, zlib.error, gzip.BadGzipFile, EOFError) as error:
            raise BackupError(f'backup cannot be read: {error}') from error
    if manifest is None or manifest.get('format') != 'poi-backup-v1':
        raise BackupError('unsupported backup')
    databases = sorted(seen & set(DATABASES))
    if (databases, len(intact), sorted(altered)) != (manifest['databases'], manifest['artifacts'], manifest['altered_artifacts']) or _audit(root, intact) != manifest['audit']:
        raise BackupError('backup contents do not match its manifest')
    return manifest


def verify_backup(file, key_path):
    """Prove a backup restores, using a private temporary directory that is then deleted."""
    with tempfile.TemporaryDirectory(prefix='poi-verify-') as temp:
        return _report(_unpack(file, load_backup_key(key_path), Path(temp)))


def restore_backup(file, key_path, target):
    """Restore into a new directory. Existing state is never overwritten or merged."""
    key, target = load_backup_key(key_path), Path(target).resolve()
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        raise BackupError(f'{target} is not empty; restore into a new directory')
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(dir=target.parent, prefix=f'.{target.name}-restoring-'))
    try:
        manifest = _unpack(file, key, staging)
        voided, active = 0, []
        if (staging/SOURCES['governance']).is_file():
            with closing(_open_existing(staging/SOURCES['governance'])) as db:
                # One of these may have been used after the backup was made.
                voided = db.execute('UPDATE approvals SET consumed=1 WHERE consumed=0 AND expires_at>?', (int(time.time()),)).rowcount
        if (staging/SOURCES['identities']).is_file():
            with closing(connect_read_only(staging/SOURCES['identities'])) as db:
                active = [row[0] for row in db.execute('SELECT id FROM evaluators WHERE enabled=1 ORDER BY id')]
        if target.exists():
            target.rmdir()
        os.rename(staging, target)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return {**_report(manifest), 'restored_to': str(target), 'approvals_voided': voided, 'active_identities': active,
            'next': 'Revoke again any identity revoked after this backup, then run recover and check your newest checkpoint.'}
