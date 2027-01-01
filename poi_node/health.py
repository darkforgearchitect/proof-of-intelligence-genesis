"""Check that PoI can keep working here: memory, disk, databases and Ollama. Repairs only what is safe to repair."""
from __future__ import annotations
import os
import shutil
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from .backup import DATABASES, DERIVED
from .hardware import GB, memory
from .ollama import OllamaError
from .tuner import FILE, record

JOURNAL_LIMIT = 64 * 1024 * 1024


def _check(name, state, detail, action=''):
    return {'check': name, 'state': state, 'detail': detail, **({'action': action} if action else {})}


def _memory():
    total, free = memory()
    detail = f'{free / GB:.1f} of {total / GB:.1f} GB is free'
    if free < min(GB, total // 16):
        return _check('memory', 'problem', detail, 'Close programs you do not need. PoI Live and the lounge host use a smaller context until there is room.')
    return _check('memory', 'warning', detail, 'A model may not fit. Close programs you do not need.') if free < total // 8 else _check('memory', 'ok', detail)


def _disk(state):
    free = shutil.disk_usage(state).free
    detail = f'{free / GB:.1f} GB is free where memory is stored'
    if free < GB:
        return _check('disk', 'problem', detail, 'Free some space now: databases can be damaged when the disk is full.')
    return _check('disk', 'warning', detail, 'Free some space. A model or a backup may not fit.') if free < 10 * GB else _check('disk', 'ok', detail)


def _damage(path):
    """The first problem SQLite finds in a file, or ''."""
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=rw', uri=True, timeout=5)) as db:
            result = db.execute('PRAGMA quick_check(1)').fetchone()[0]
            return '' if result == 'ok' else result
    except sqlite3.OperationalError as error:
        if 'locked' in str(error) or 'busy' in str(error):
            return ''  # in use, so it opens
        return str(error)
    except sqlite3.DatabaseError as error:
        return str(error)


def _database(path, repair, state):
    damage, name = _damage(path), path.name
    if damage and name == DERIVED:
        if not repair:
            return _check(name, 'problem', f'damaged: {damage}', 'Run health --repair. It only holds a search index, which is built again.')
        aside = path.with_name(f'{name}.damaged-{int(time.time())}')
        try:
            for suffix in ('-wal', '-shm'):
                path.with_name(name + suffix).unlink(missing_ok=True)
            os.replace(path, aside)
        except OSError as error:
            return _check(name, 'problem', f'damaged, and in use: {error}', 'Stop PoI, then run health --repair again.')
        record(state, f'set the damaged {name} aside as {aside.name}', damage)
        return _check(name, 'repaired', f'set aside as {aside.name}; search builds a new index')
    if damage:
        return _check(name, 'problem', f'damaged: {damage}', 'Stop PoI and restore your latest backup into a new folder: python -m poi_node.governance_cli restore. Do not delete this file.')
    journal = path.with_name(name + '-wal')
    if journal.is_file() and journal.stat().st_size > JOURNAL_LIMIT:
        if not repair:
            return _check(name, 'warning', f'{journal.stat().st_size // 1024**2} MB of changes wait to be merged', 'Run health --repair.')
        with closing(sqlite3.connect(path, timeout=5)) as db:
            busy = db.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone()[0]
        return _check(name, 'warning' if busy else 'repaired', 'still in use; try again later' if busy else 'waiting changes were merged')
    return None


def _ollama(ollama, model):
    try:
        version = ollama.get('/api/version').get('version')
        if not model:
            return _check('ollama', 'ok', f'version {version} answers')
        began = time.monotonic()
        # Loading a model can take a minute from a slow disk; longer means it hangs.
        client = type(ollama)(ollama.url, 180, ollama.context, ollama.options)
        client.post('/api/chat', {'model': model, 'messages': [{'role': 'user', 'content': 'Say OK.'}], 'stream': False, 'think': False, 'options': {'num_predict': 4}}, patient=False)
        return _check('ollama', 'ok', f'version {version}; {model} answered in {time.monotonic() - began:.1f} s')
    except OllamaError as error:
        return _check('ollama', 'problem', str(error), 'Quit Ollama from its icon near the clock and start it again. PoI never restarts it by itself.')


def health(state, ollama=None, model=None, repair=False):
    """Return {'ok','checks'}. `ok` is False when something needs a person."""
    root = Path(state)
    root.mkdir(parents=True, exist_ok=True)
    present = [root/name for name in (*DATABASES, DERIVED) if (root/name).is_file()]
    databases = [found for path in present if (found := _database(path, repair, state))]
    checks = [_memory(), _disk(root), *databases]
    if len([item for item in databases if item['state'] == 'problem']) == 0:
        checks.append(_check('databases', 'ok', f'{len(present)} checked'))
    if ollama:
        checks.append(_ollama(ollama, model))
    return {'ok': all(item['state'] != 'problem' for item in checks), 'checks': checks, 'settings': str(root/FILE)}
