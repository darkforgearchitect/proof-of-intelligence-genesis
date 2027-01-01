"""The workshop: what agents have made that works, kept where every agent can find and use it again.

An item is proven when it is built in, when PoI measured that it passes its tests, or when a person
reviewed it. Anything else can be found only by asking for it. Agents publish; only a person accepts,
and only a person's command starts a program. Every change is a new version, and nothing is overwritten.
"""
from __future__ import annotations
import hashlib
import json
import re
import sqlite3
import time
from pathlib import Path
from . import documents, gates, intent as intents
from .paths import relative
from .personas import STACK, slug
from .security_scan import refuse_personal
from .toolbox import STACKS, blueprint
from .verifier import verify

DATA = Path(__file__).resolve().parent/'workshop_data'
# What agents can publish. Tools and frameworks also come from PoI itself; projects and workspaces are kept in projects.py.
KINDS = {
    'artifact': 'a document, design, report or program that was made once',
    'algorithm': 'a program with exact inputs, output and tests',
    'tool': 'a program with exact inputs and output that agents may run once a person accepted it',
    'gate': 'a quantum gate with its matrix, or a quality gate that work must pass',
    'agent': 'a role with instructions that a model can take',
    'workflow': 'steps with an agent and quality gates, from which a project is made',
    'stack': 'a tech stack for a workstation: languages, tools, agents, workflow and starter',
    'package': 'a set of documents with blanks, such as the papers of a new company',
    'framework': 'a starter with files for a new workspace, or a library PoI can check code against',
}
ELSEWHERE = {'project': 'work in progress with its tasks', 'workspace': 'a folder that agents may use'}
# Quality gates, which a task names. PoI judges the first four from what it measured itself, never from what an agent says.
QUALITY = {
    'result': ('Written result', 'There is a written result.'),
    'compiles': ('Compiles', 'The compiler or checker of the language accepted exactly this version.'),
    'tests': ('Tests passed', 'PoI ran the tests of the item and all passed.'),
    'secure': ('No open security leads', 'The security scan found nothing above low.'),
    'owner': ('Owner decides', 'A person must accept the task before work that needs it can start.'),
}
NAME = re.compile(r'[a-z0-9]+(?:-[a-z0-9]+)*')
REF = re.compile(r'(?:poi://)?([a-z]+)[:/]([a-z0-9-]{1,80})(?:@(\d{1,9}))?')
BODY = 200_000  # characters
STEPS = 20
FILES = 50
SCHEMA = '''
CREATE TABLE IF NOT EXISTS items(
    id INTEGER PRIMARY KEY, namespace TEXT NOT NULL, kind TEXT NOT NULL, name TEXT NOT NULL, version INTEGER NOT NULL,
    title TEXT NOT NULL, summary TEXT NOT NULL, body TEXT NOT NULL, sha256 TEXT NOT NULL, source TEXT NOT NULL, evidence TEXT,
    status TEXT NOT NULL DEFAULT 'unverified' CHECK(status IN ('unverified','reviewed','retired')), reviewer TEXT, why TEXT, created_at INTEGER NOT NULL,
    UNIQUE(namespace, kind, name, version));
'''


def steps(given):
    """Checked workflow steps. A step can only need earlier ones, so there is never a circle."""
    if not isinstance(given, list) or not 1 <= len(given) <= STEPS:
        raise ValueError(f'a workflow is a list of 1 to {STEPS} steps')
    return [step(item, number) for number, item in enumerate(given, 1)]


def step(item, number):
    """One checked step or task, which comes at place `number`."""
    if not isinstance(item, dict) or (unknown := sorted(set(item) - {'title', 'agent', 'task', 'needs', 'gates', 'part', 'language', 'file'})):
        raise ValueError(f'step {number} has an unknown field: {unknown[0]}' if isinstance(item, dict) else f'step {number} must be an object')
    for field, limit in (('title', 120), ('agent', 64), ('task', 4000)):
        if not isinstance(item.get(field), str) or not 0 < len(item[field].strip()) <= limit:
            raise ValueError(f'step {number} needs {field} as text of 1 to {limit} characters')
    needs, wanted = item.get('needs') or [], item.get('gates') or ['result']
    if not isinstance(needs, list) or not all(type(need) is int and 0 < need < number for need in needs):
        raise ValueError(f'step {number}: needs must list numbers of earlier steps')
    if not isinstance(wanted, list) or not all(isinstance(name, str) and name in QUALITY for name in wanted):
        raise ValueError(f'step {number}: gates can be {", ".join(QUALITY)}')
    for field in ('part', 'language', 'file'):
        if item.get(field) is not None and not isinstance(item[field], str):
            raise ValueError(f'step {number}: {field} must be text')
    if {'compiles', 'tests', 'secure'} & set(wanted) and not item.get('language'):
        raise ValueError(f'step {number}: its gates judge a program, so it needs a language')
    return {'title': ' '.join(item['title'].split()), 'agent': item['agent'].strip(), 'task': item['task'].strip(), 'needs': sorted(set(needs)), 'gates': list(dict.fromkeys(wanted)),
            'part': item.get('part'), 'language': item.get('language'), 'file': relative(item['file']) if item.get('file') else None}


def judge(wanted, evidence, text=''):
    """{gate: 'passed', 'failed' or why it is still waiting}, from evidence that PoI recorded."""
    evidence = evidence or {}
    found = {'result': 'passed' if text.strip() else 'failed', 'owner': 'waiting: a person must accept it'}
    compiled, tests = (evidence.get('compile') or {}).get('state'), evidence.get('tests') or {}
    found['compiles'] = compiled if compiled in ('passed', 'failed') else f'waiting: {(evidence.get("compile") or {}).get("why") or "PoI has not compiled it yet"}'
    found['tests'] = tests['state'] if tests.get('state') in ('passed', 'failed') else f'waiting: {tests.get("why") or "no test has run"}'
    leads = [item for item in evidence.get('security', []) if item['level'] != 'low'] if 'security' in evidence else None
    found['secure'] = 'waiting: it has not been scanned yet' if leads is None else 'failed' if leads else 'passed' if evidence.get('rules') else 'waiting: PoI has no security rules for this language, so a person must look'
    return {name: found[name] for name in wanted}


class Workshop:
    def __init__(self, state, namespace='default'):
        root = Path(state)
        root.mkdir(parents=True, exist_ok=True)
        self.namespace = namespace
        self.db = sqlite3.connect(str(root/'workshop.db'), isolation_level=None, timeout=15)
        self.db.row_factory = sqlite3.Row
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.executescript(SCHEMA)

    def close(self):
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    # Finding

    def all(self, kind=None, proven=True):
        """The newest version of each item, without its content. With `proven`, the newest that is proven."""
        found = {(item['kind'], item['name']): item for item in built_in()}
        for row in self.db.execute("SELECT * FROM items WHERE namespace=? AND status!='retired' ORDER BY id", (self.namespace,)):
            item = _item(row)
            if item['proven'] or not proven:
                found[item['kind'], item['name']] = item
        return [{key: value for key, value in item.items() if key != 'body'} for item in found.values() if kind in (None, item['kind'])]

    def get(self, ref):
        """One item with its content: the version named after @, else the newest proven one, else the newest."""
        match = REF.fullmatch(ref.strip())
        if match is None:
            raise ValueError(f'{ref!r} is not a reference. It looks like algorithm:task-order or algorithm:task-order@2')
        kind, name, version = match.groups()
        rows = [_item(row) for row in self.db.execute('SELECT * FROM items WHERE namespace=? AND kind=? AND name=? ORDER BY version DESC', (self.namespace, kind, name))]
        if version is None:
            item = next((item for item in built_in() if (item['kind'], item['name']) == (kind, name)), None)
            usable = [item for item in rows if item['trust'] != 'retired']
            item = item or next((item for item in usable if item['proven']), None) or next(iter(usable), None)
            if item and usable and usable[0].get('version', 0) > item.get('version', 10**9):
                item = {**item, 'newer_unproven': usable[0]['ref']}
        else:
            item = next((item for item in rows if item['version'] == int(version)), None)
        if item is None:
            raise ValueError(f'the workshop has no {ref}. Search it to see what there is')
        return item

    # Adding

    def publish(self, kind, title, summary, source, languages, language=None, code=None, tests=None, details=None, imports='', compile_=True):
        """Save a new version. Its evidence is what PoI can measure without starting it."""
        if kind not in KINDS:
            raise ValueError(f'kind must be one of: {", ".join(KINDS)}')
        refuse_personal(title, summary, code, tests, details)
        title, summary = ' '.join(title.split()), ' '.join(summary.split())
        name = slug(title)[:80].strip('-')
        if not name or len(title) > 120 or not 0 < len(summary) <= 500:
            raise ValueError('an item needs a title of at most 120 characters with letters or digits, and a summary of at most 500')
        if any((item['kind'], item['name']) == (kind, name) for item in built_in()):
            raise ValueError(f'{kind}:{name} is built in. Choose another title')
        body, evidence = self._body(kind, languages, language, code, tests, details, imports, compile_)
        text = json.dumps(body, ensure_ascii=False, sort_keys=True)
        if len(text) > BODY:
            raise ValueError(f'an item can hold at most {BODY} characters')
        digest = hashlib.sha256(text.encode('utf-8')).hexdigest()
        self.db.execute('BEGIN IMMEDIATE')
        try:
            last = self.db.execute('SELECT * FROM items WHERE namespace=? AND kind=? AND name=? ORDER BY version DESC LIMIT 1', (self.namespace, kind, name)).fetchone()
            if last and last['sha256'] == digest and last['status'] != 'retired':
                self._add_evidence(last, evidence)
                version, known = last['version'], True
            else:
                version, known = (last['version'] if last else 0) + 1, False
                self.db.execute('INSERT INTO items(namespace,kind,name,version,title,summary,body,sha256,source,evidence,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                                (self.namespace, kind, name, version, title, summary, text, digest, source, json.dumps(evidence) if evidence else None, int(time.time())))
            self.db.execute('COMMIT')
        except BaseException:
            self.db.execute('ROLLBACK')
            raise
        item = self.get(f'{kind}:{name}@{version}')
        return {**{key: item[key] for key in ('ref', 'trust', 'proven', 'evidence')}, **({'already_known': True} if known else {})}

    def _body(self, kind, languages, language, code, tests, details, imports, compile_):
        """Check the content of an item by its kind. Returns (content, evidence)."""
        if kind in ('algorithm', 'tool') and not (language and code and tests):
            raise ValueError(f'{"an" if kind == "algorithm" else "a"} {kind} needs language, code and tests (a PoI Intent with inputs, output and [[tests]])')
        if kind in ('artifact', 'algorithm', 'tool'):
            if not code and not (details or '').strip():
                raise ValueError('an artifact needs code with its language, or its text in details')
            if code and not language:
                raise ValueError('name the language of the code')
            if not code:
                return {'text': details}, None
            language = languages.get(language)['name']
            intent = intents.parse(tests) if tests else None
            if kind != 'artifact' and not intent['tests']:
                raise ValueError('the intent needs at least one [[tests]] table')
            own = sorted(set(imports.split()))
            if not all(module.isidentifier() for module in own):
                raise ValueError('imports names the modules of the same project that the code uses, separated by spaces, such as "data service"')
            body = {'language': language, 'code': code, **({'tests': tests} if tests else {}), **({'text': details} if details else {}), **({'imports': own} if own else {})}
            return body, recorded(verify(languages, language, code, intent, scanners=False, own=own)) if compile_ else None
        if not (details or '').strip():
            raise ValueError({'agent': 'put the instructions of the agent in details', 'workflow': 'put the steps in details, as a JSON list', 'gate': 'put the matrix in details, as a JSON list of rows',
                              'framework': 'put the files in details, as a JSON object of file names and texts', 'stack': 'put the stack in details, as a JSON object with languages, tools and agents',
                              'package': 'put the package in details, as a JSON object with fields and files'}[kind])
        if kind == 'agent':
            if len(details.strip()) > 4000:
                raise ValueError('the instructions of an agent can have at most 4000 characters')
            return {'instructions': details.strip()}, None
        try:
            given = json.loads(details)
        except (ValueError, RecursionError) as error:
            raise ValueError(f'details must be JSON: {error}') from None
        if kind == 'workflow':
            return {'steps': steps(given)}, None
        if kind == 'stack':
            return blueprint(given), None
        if kind == 'package':
            return documents.checked(given), None
        if kind == 'gate':
            matrix = gates.read(given)
            if not gates.unitary(matrix):
                raise ValueError('this matrix is not unitary, so it is not a gate: its columns must have length 1 and be at right angles')
            return {'matrix': gates.written(matrix), 'unitary': True}, {'measured': 'PoI calculated that the matrix is unitary', 'at': int(time.time())}
        if not isinstance(given, dict) or not 1 <= len(given) <= FILES or not all(isinstance(text, str) for text in given.values()):
            raise ValueError(f'a framework holds 1 to {FILES} files, as an object of file names and texts')
        files = {relative(file): text for file, text in given.items()}
        if len({file.lower() for file in files}) != len(given):
            raise ValueError('two file names are the same on Windows, which ignores capitals')
        return {'files': files}, None

    def _add_evidence(self, row, new):
        """Evidence belongs to the exact content it was measured on, which never changes."""
        if new:
            old = json.loads(row['evidence'] or '{}')
            # A check that did not run must not hide one that did.
            kept = {key: old[key] for key in ('compile', 'tests') if (old.get(key) or {}).get('state') in ('passed', 'failed') and (new.get(key) or {}).get('state') not in ('passed', 'failed')}
            self.db.execute('UPDATE items SET evidence=? WHERE id=?', (json.dumps({**old, **new, **kept}), row['id']))

    # What only a person's command reaches

    def check(self, ref, languages, run_tests=False, scanners=True):
        """Compile, scan and, when asked, test an item again, and record what was measured."""
        item = self.get(ref)
        if 'code' not in item['body']:
            raise ValueError(f'{item["ref"]} holds no program to check')
        intent = intents.parse(item['body']['tests']) if item['body'].get('tests') else None
        report = verify(languages, item['body']['language'], item['body']['code'], intent, run_tests, scanners, item['body'].get('imports', ()))
        if item['trust'] != 'built in':
            self._add_evidence(self._row(item), recorded(report))
        return {'ref': item['ref'], **report}

    def record(self, ref, report):
        """Keep a report that PoI made for exactly this content."""
        self._add_evidence(self._row(self.get(ref)), recorded(report))

    def accept(self, ref, reviewer, why, personas):
        """A person vouches for one version. An accepted agent joins the team."""
        item = self._mine(ref)
        _signed(reviewer, why)
        if (item['evidence'] or {}).get('compile', {}).get('state') == 'failed' or (item['evidence'] or {}).get('tests', {}).get('state') == 'failed':
            raise ValueError(f'{item["ref"]} fails its checks. Publish a corrected version first')
        if item['kind'] == 'agent':
            self._hire(item, personas)
        self.db.execute("UPDATE items SET status='reviewed',reviewer=?,why=? WHERE id=?", (reviewer.strip(), why.strip(), self._row(item)['id']))
        return self.get(item['ref'])

    def vouch(self, ref, reviewer, why):
        """An artifact whose task a person accepted is reviewed with it. Other kinds start or instruct something, so they need accept()."""
        self.db.execute("UPDATE items SET status='reviewed',reviewer=?,why=? WHERE id=? AND kind='artifact' AND status='unverified'", (reviewer.strip(), why.strip(), self._row(self.get(ref))['id']))

    def _hire(self, item, personas):
        name = slug(item['title'])
        held = next((persona for persona in personas.all() if persona['name'] == name), None)
        earlier = [json.loads(row['body'])['instructions'] for row in self.db.execute("SELECT body FROM items WHERE namespace=? AND kind='agent' AND name=? AND reviewer IS NOT NULL", (self.namespace, item['name']))]
        if held and (held['built_in'] or held['instructions'] not in (*earlier, item['body']['instructions'])):
            raise ValueError(f'there is already an agent {name!r} that did not come from the workshop. Publish this one under another title, or remove yours first')
        personas.save(item['title'], item['body']['instructions'])

    def retire(self, ref, reviewer, why):
        """Take a version out of use. It stays readable by its version number."""
        item = self._mine(ref)
        _signed(reviewer, why)
        self.db.execute("UPDATE items SET status='retired',reviewer=?,why=? WHERE id=?", (reviewer.strip(), why.strip(), self._row(item)['id']))
        return {'ref': item['ref'], 'trust': 'retired'}

    def _mine(self, ref):
        item = self.get(ref)
        if item['trust'] == 'built in':
            raise ValueError(f'{item["ref"]} is built in and needs no decision')
        if '@' not in ref and self.db.execute('SELECT COUNT(*) FROM items WHERE namespace=? AND kind=? AND name=?', (self.namespace, item['kind'], item['name'])).fetchone()[0] > 1:
            raise ValueError(f'{ref} has several versions. Name the one you looked at, such as {item["ref"]}')
        return item

    def _row(self, item):
        return self.db.execute('SELECT * FROM items WHERE namespace=? AND kind=? AND name=? AND version=?', (self.namespace, item['kind'], item['name'], item['version'])).fetchone()

    def run(self, ref, inputs, languages):
        """Start a built-in or reviewed program once. Callers ask a person first, by a command or a flag."""
        item = self.get(ref)
        if item['trust'] not in ('built in', 'reviewed'):
            raise ValueError(f'{item["ref"]} is {item["trust"]}. A person must look at it and accept it before it can run: dev workshop accept {item["ref"]}')
        if item['kind'] not in ('algorithm', 'tool'):
            raise ValueError(f'only algorithms and tools can run, not {item["kind"]}s')
        return {'ref': item['ref'], 'output': intents.call(languages.get(item['body']['language']), item['body']['code'], intents.parse(item['body']['tests']), inputs)}


def _signed(reviewer, why):
    if not reviewer.strip() or not why.strip():
        raise ValueError('a decision needs a name and a reason')


def recorded(report):
    """The part of a report that is kept as evidence."""
    tests = report.get('tests')
    return {'at': int(time.time()), 'tool': report['compile'].get('tool'), 'compile': {key: report['compile'][key] for key in ('state', 'proves', 'why', 'output') if key in report['compile']},
            **({} if any('secrets only' in name for name in report['security']['scanners']) else {'rules': True}), 'security': [{'level': item['level'], 'line': item.get('line'), 'rule': item.get('rule')} for item in report['security']['findings']],
            'tests': {key: tests[key] for key in ('state', 'passed', 'total', 'why', 'failures') if key in tests} if tests else {'state': 'not run', 'why': 'no tests were given'}}


def _item(row):
    evidence = json.loads(row['evidence']) if row['evidence'] else None
    trust = row['status']
    proven = trust == 'reviewed' or trust == 'unverified' and bool(evidence) and ('measured' in evidence or evidence['tests']['state'] == 'passed')
    return {'ref': f'{row["kind"]}:{row["name"]}@{row["version"]}', 'kind': row['kind'], 'name': row['name'], 'version': row['version'], 'title': row['title'], 'summary': row['summary'], 'trust': trust, 'proven': proven,
            'evidence': evidence, 'by': row['source'], 'at': row['created_at'], **({'reviewer': row['reviewer'], 'why': row['why']} if row['reviewer'] else {}), 'body': json.loads(row['body'])}


_BUILT_IN = []


def built_in():
    """Items that come with PoI and are tested with it. Read once."""
    if not _BUILT_IN:
        def add(kind, name, title, summary, body, tested):
            _BUILT_IN.append({'ref': f'{kind}:{name}', 'kind': kind, 'name': name, 'title': title, 'summary': summary, 'trust': 'built in', 'proven': True, 'evidence': {'tested': tested}, 'by': 'PoI', 'body': body})
        for path in sorted((DATA/'algorithms').glob('*.toml')):
            tests = path.read_text('utf-8')
            intent = intents.parse(tests)
            add('algorithm', path.stem, intent['name'].capitalize(), intent['goal'], {'language': 'python', 'code': path.with_suffix('.py').read_text('utf-8'), 'tests': tests}, f'its {len(intent["tests"])} tests run with the tests of PoI')
        for name in gates.GATES:
            gate = gates.gate(name)
            add('gate', name, gate.pop('title'), gate.pop('use'), {'quantum': True, **gate}, 'its matrix is checked against the rules of quantum gates, and against Cirq where that is installed')
        for name, (title, meaning) in QUALITY.items():
            add('gate', f'quality-{name}', title, meaning, {'quantum': False, 'use': f'name it as {name!r} in the gates of a task'}, 'applied and tested by PoI')
        for name, flow in json.loads((DATA/'workflows.json').read_text('utf-8')).items():
            add('workflow', name, flow['title'], flow['summary'], {'steps': steps(flow['steps'])}, 'its agents, gates and order are checked; the quality of the work depends on who does it')
        add('workflow', 'agent-stack', 'The agents of a software project', 'Who does what, from plan to release', {'groups': {group: list(names) for group, names in STACK.items()}, 'use': 'dev stack shows their models; dev stack --setup makes each group a swarm'}, 'every agent exists')
        for name, stack in STACKS.items():
            add('stack', name, stack['title'], stack['summary'], blueprint({key: value for key, value in stack.items() if key not in ('title', 'summary')}), 'its names are checked with the tests of PoI; the tools are yours to install')
        for name, package in documents.built_in().items():
            add('package', name, package.pop('title'), package.pop('summary'), package, 'PoI checks that every blank is asked for and filled. No lawyer has reviewed the texts')
        for folder in sorted((DATA/'starters').iterdir()):
            files = {path.relative_to(folder).as_posix(): path.read_text('utf-8') for path in sorted(folder.rglob('*')) if path.is_file() and '__pycache__' not in path.parts}
            about = json.loads(files.pop('starter.json'))
            add('framework', folder.name, about['title'], about['summary'], {'files': files, 'start': about['start'], 'test': about['test']}, 'it is started and its own tests run with the tests of PoI')
    return [dict(item) for item in _BUILT_IN]
