"""Programming languages PoI can write, each with a guide, a tested example and a compiler check.

A check compiles or analyses one file in an empty temporary folder. It never starts the program.
Add any other language with `languages --add`; only a person can, because a check names a command to run.
"""
from __future__ import annotations
import hashlib
import importlib.util
import json
import os
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from importlib import metadata
from pathlib import Path

DATA = Path(__file__).resolve().parent/'language_data'
CHECKER = Path(__file__).resolve().parent/'source_check.py'
RUBY_CHECKER = CHECKER.with_suffix('.rb')
OWN = 'poi-own-modules.txt'  # tells PoI's Python checker which imports are files of the same project
UNABLE = 75  # exit code of PoI's own checkers when a library they need does not start
NAME = re.compile(r'[a-z0-9][a-z0-9+#._-]{0,39}')
CODE_LIMIT = 100_000  # characters
OUTPUT_LIMIT = 4000  # characters of compiler output kept
SECONDS = 90
OBJECT_FORMAT = {'win32': 'win64', 'darwin': 'macho64'}.get(sys.platform, 'elf64')
REMEMBERED = 3600  # seconds a result is reused for unchanged code; short, because a tool can be updated behind its launcher
PLACES = {'{out}': 'poi-output', '{python}': sys.executable, '{checker}': str(CHECKER), '{ruby_checker}': str(RUBY_CHECKER), '{object_format}': OBJECT_FORMAT}
ANSI = re.compile(r'\x1b\[[0-9;?]*[A-Za-z]')
# A compiler can copy an environment variable into its messages, so it gets none that could hold a secret.
KEPT = {'PATH', 'PATHEXT', 'HOME', 'USERPROFILE', 'HOMEDRIVE', 'HOMEPATH', 'SYSTEMROOT', 'SYSTEMDRIVE', 'WINDIR', 'COMSPEC', 'TEMP', 'TMP', 'TMPDIR',
        'APPDATA', 'LOCALAPPDATA', 'PROGRAMDATA', 'PROGRAMFILES', 'PROGRAMFILES(X86)', 'PROGRAMW6432', 'NUMBER_OF_PROCESSORS', 'PROCESSOR_ARCHITECTURE', 'OS',
        'LANG', 'LC_ALL', 'LC_CTYPE', 'XDG_CACHE_HOME', 'XDG_CONFIG_HOME', 'PYTHONPATH', 'VIRTUAL_ENV', 'RUSTUP_HOME', 'RUSTUP_TOOLCHAIN', 'CARGO_HOME', 'GOROOT', 'GOPATH',
        'GOCACHE', 'GOMODCACHE', 'PUB_CACHE', 'FLUTTER_ROOT', 'INCLUDE', 'LIB', 'LIBPATH', 'GEM_HOME', 'GEM_PATH', 'SOLC_VERSION', 'NVM_DIR', 'NVM_HOME', 'NVM_SYMLINK'}
FIXED = {'NO_COLOR': '1', 'PYTHONIOENCODING': 'utf-8', 'PYTHONDONTWRITEBYTECODE': '1', 'CGO_ENABLED': '0', 'GOFLAGS': '-mod=mod', 'GOPROXY': 'off', 'GOTOOLCHAIN': 'local',
         'QDK_PYTHON_TELEMETRY': 'none', 'GOTELEMETRY': 'off', 'CI': 'true'}


class Languages:
    """Built-in languages plus the user's own, which may replace a built-in one. Read again on every call."""

    def __init__(self, state):
        root = Path(state)
        root.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(root/'languages.db'), isolation_level=None, timeout=15)
        self.db.execute('CREATE TABLE IF NOT EXISTS languages(name TEXT PRIMARY KEY, entry TEXT NOT NULL)')
        self.db.execute('CREATE TABLE IF NOT EXISTS checked(key TEXT PRIMARY KEY, result TEXT NOT NULL, at INTEGER NOT NULL)')

    def close(self):
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def all(self):
        own = {name: {**json.loads(entry), 'built_in': False} for name, entry in self.db.execute('SELECT name,entry FROM languages ORDER BY name')}
        built_in = {}
        for entry in json.loads((DATA/'index.json').read_text('utf-8')):
            built_in[entry['name']] = {**entry, 'example': (DATA/entry['example']).read_text('utf-8'), 'built_in': True}
        return list({**built_in, **own}.values())

    def find(self, wanted):
        """Match a name, title, alias or file extension, or return None."""
        wanted = ' '.join(wanted.lower().split())
        everything = self.all()
        for keys in (lambda item: (item['name'],), lambda item: (item['title'].lower(), *item['aliases']), lambda item: (item['extension'], item['extension'][1:])):
            for item in everything:
                if wanted in keys(item):
                    return item
        return None

    def mentioned(self, text):
        """The language a request names, such as "write it in Rust", or None."""
        everything, found = self.all(), []
        for pattern, names, flags in ((r'\b(?:in|using|with|to)\s+{}(?![\w+#-])', lambda item: (item['title'], item['name'], *item['aliases']), re.IGNORECASE),
                                      (r'(?<![\w-]){}(?![\w+#-])', lambda item: (item['title'],) if len(item['title']) > 4 or '#' in item['title'] else (), 0)):
            found += [item for item in everything if any(re.search(pattern.format(re.escape(name)), text, flags) for name in names(item))]
        # "A Django page in Python" means Django.
        return next((item for item in found if item.get('part_of') == found[0]['name']), found[0]) if found else None

    def get(self, wanted):
        found = self.find(wanted)
        if found is None:
            raise ValueError(f'{wanted!r} is not a known language. Known: {", ".join(item["name"] for item in self.all())}. '
                             f'A person can add it with: languages --add {re.sub("[^a-z0-9+#._-]+", "-", wanted.lower()).strip("-") or "NAME"}')
        return found

    def add(self, name, title='', extension='', command=None, use='', guide=(), example='', install='', docs=''):
        """Save a language. `command` is a list of arguments, with {file} where the source file goes and optionally {out}."""
        name = name.lower()
        entry = {'name': name, 'title': (title or name.capitalize()).strip(), 'aliases': [], 'extension': extension or '.' + re.sub('[^a-z0-9]', '', name),
                 'use': use, 'guide': [line.strip() for line in guide if line.strip()], 'example': example, 'checks': [], 'install': install, 'docs': docs}
        if not NAME.fullmatch(name) or len(entry['title']) > 60:
            raise ValueError('a language name needs 1 to 40 letters, digits or + # . _ -, and a title at most 60 characters')
        if not re.fullmatch(r'\.[A-Za-z0-9.]{1,15}', entry['extension']):
            raise ValueError('an extension looks like .zig')
        if len(json.dumps(entry)) > 40_000:
            raise ValueError('the guide and example are too long')
        if command:
            if '{file}' not in ' '.join(command):
                raise ValueError('the check command needs {file} where the source file goes')
            entry['checks'] = [{'tool': command[0], 'steps': [list(command)], 'proves': 'whatever this command checks'}]
        self.db.execute('INSERT INTO languages VALUES(?,?) ON CONFLICT DO UPDATE SET entry=excluded.entry', (name, json.dumps(entry)))
        return self.get(name)

    def remove(self, name):
        if self.db.execute('DELETE FROM languages WHERE name=?', (name.lower(),)).rowcount != 1:
            raise ValueError(f'{name!r} is not a language you added')

    def check(self, wanted, code, seconds=SECONDS, own=()):
        """Compile or analyse code. `state` is passed, failed or not checked. `own` names modules of the same project, which are not looked into."""
        language = self.get(wanted)
        if not code.strip() or len(code) > CODE_LIMIT:
            raise ValueError(f'code must be 1 to {CODE_LIMIT} characters')
        check = checker(language)
        if check is None:
            how = f' Install: {language["install"]}' if language['checks'] and language['install'] else ''
            return {'language': language['name'], 'state': 'not checked', 'why': f'no compiler or checker for {language["title"]} is installed.{how}'}
        key = hashlib.sha256(json.dumps([check, _tool_identity(check), code, *([sorted(own)] if own else [])]).encode('utf-8')).hexdigest()
        now = int(time.time())
        if known := self.db.execute('SELECT result FROM checked WHERE key=? AND at>?', (key, now - REMEMBERED)).fetchone():
            return {**json.loads(known[0]), 'seconds': 0, 'reused': True}
        result = self._compile(language, check, code, seconds, own)
        if result['state'] != 'not checked' and 'is installed here' not in result.get('output', ''):  # that can change at any time
            self.db.execute('INSERT OR REPLACE INTO checked VALUES(?,?,?)', (key, json.dumps(result), now))
            self.db.execute('DELETE FROM checked WHERE at<=?', (now - REMEMBERED,))
        return result

    @staticmethod
    def _compile(language, check, code, seconds, own=()):
        started = time.monotonic()
        with tempfile.TemporaryDirectory(prefix='poi-check-', ignore_cleanup_errors=True) as folder:
            work = Path(folder).resolve()
            file = check.get('source') or 'program' + language['extension']
            for name, text in {**check.get('files', {}), **({OWN: '\n'.join(own)} if own else {}), file: code}.items():
                (work/name).parent.mkdir(parents=True, exist_ok=True)
                (work/name).write_text(text, 'utf-8', newline='\n')
            values = {**PLACES, '{file}': file}
            result = {'language': language['name'], 'tool': check['tool'], 'proves': check['proves']}

            def step(command):
                return run([fill(part, values) for part in command], work, seconds)
            for command in check.get('prepare', []):  # alternatives; the first that works is enough
                code_, output = step(command)
                if code_ == 0:
                    break
            else:
                if check.get('prepare'):
                    return {**result, 'state': 'not checked', 'why': f'{check["tool"]} could not prepare: {output[-500:]}'}
            for command in check['steps']:
                code_, output = step(command)
                if code_ != 0:
                    break
        if code_ is None:
            return {**result, 'state': 'not checked', 'why': f'{check["tool"]} did not finish within {seconds} s'}
        if code_ == UNABLE and {'{checker}', '{ruby_checker}'} & set(command):
            return {**result, 'state': 'not checked', 'why': output}
        return {**result, 'state': 'passed' if code_ == 0 else 'failed', 'seconds': round(time.monotonic() - started, 1), **({'output': output} if code_ != 0 else {})}


def _tool_identity(check):
    """Something that changes when the tool is updated, found without starting it."""
    if check.get('needs'):
        return [importlib.util.find_spec(module).origin for module in check['needs']] + _versions(check['needs']) + [sys.version, CHECKER.stat().st_mtime_ns]
    if check['steps'][0][0] == '{python}':
        return [sys.version, CHECKER.stat().st_mtime_ns]
    path = Path(shutil.which(check['tool'])).resolve()
    own = [RUBY_CHECKER.stat().st_mtime_ns] if '{ruby_checker}' in check['steps'][0] else []
    return [str(path), path.stat().st_mtime_ns, path.stat().st_size, *own]


def _versions(modules):
    owners = metadata.packages_distributions()
    return [f'{package} {metadata.version(package)}' for module in modules for package in owners.get(module, [])]


def checker(language):
    """The first check of this language whose tool is installed, or None."""
    for check in language['checks']:
        if check.get('needs'):
            if all(importlib.util.find_spec(module) for module in check['needs']):
                return check
        elif check['steps'][0][0] == '{python}' or shutil.which(check['tool']):
            return check
    return None


def version(language):
    """What the installed tool says its version is, or None."""
    check = checker(language)
    if check is None:
        return None
    if check['steps'][0][0] == '{python}':
        if not check.get('needs'):
            return f'Python {sys.version.split()[0]}'
        return next(iter(_versions(check['needs'])), check['tool'])
    code, output = run([check['tool'], 'version' if check['tool'] == 'go' else '--version'], tempfile.gettempdir(), 30)
    return next((line.strip()[:120] for line in output.splitlines() if re.search(r'\d+\.\d+', line)), check['tool']) if code == 0 else check['tool']


def fill(text, values):
    for key, value in values.items():
        text = text.replace(key, value)
    return text


def run(command, folder, seconds):
    """Return (exit code, or None when out of time, output and errors together). Ends every process it started."""
    code, output, _ = start(command, folder, seconds, together=True)
    text = ANSI.sub('', output).replace(str(folder) + os.sep, '').replace(str(folder), '.')
    text = '\n'.join(line.rstrip() for line in text.splitlines() if line.strip() and not re.match(r'\s+at .+:\d+:\d+\)?$', line))
    return code, text if len(text) <= OUTPUT_LIMIT else text[:OUTPUT_LIMIT] + '\n[cut]'


def start(command, folder, seconds, together=False, fixed=FIXED):
    """Run one program without input and with a trimmed environment. Return (exit code or None, output, errors)."""
    program = shutil.which(command[0])
    if program is None:
        return 127, f'{command[0]} is not installed', ''
    environment = {key: value for key, value in os.environ.items() if key.upper() in KEPT} | fixed
    options = {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {'start_new_session': True}
    # Files rather than pipes: a leftover grandchild could hold a pipe open for ever.
    with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
        with closing(_Process([program, *command[1:]], cwd=folder, env=environment, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT if together else errors, **options)) as process:
            try:
                code = process.wait(seconds)
            except subprocess.TimeoutExpired:
                code = None
        texts = []
        for stream in (output, errors):
            stream.seek(0)
            texts.append(stream.read(200_000).decode('utf-8', 'replace').replace('\r\n', '\n'))
    return code, *texts


class _Process(subprocess.Popen):
    def close(self):
        """End the whole process tree, also when the main process has already finished."""
        if os.name == 'nt':
            if self.poll() is None:
                subprocess.run(['taskkill', '/T', '/F', '/PID', str(self.pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        else:
            try:
                os.killpg(self.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        self.wait()
