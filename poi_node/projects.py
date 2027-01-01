"""Projects with tasks and quality gates, and the folders that agents may work in.

Agents take tasks and hand in results. PoI judges the gates from what it measured, and only a person
accepts. A workspace is a folder that a person named; agents reach nothing outside it.
"""
from __future__ import annotations
import hashlib
import json
import os
import re
import time
import uuid
from pathlib import Path
from .personas import slug
from .security_scan import SECRET, refuse_personal
from .paths import relative
from .workshop import judge, step

TASKS = 60
FILE = 200_000  # bytes of a file that agents can read or write
LISTED = 500
KEPT = 20  # earlier versions of each file
MACHINE = {'compiles', 'tests', 'secure'}
SKIPPED = {'node_modules', '__pycache__', 'venv', 'env', 'target', 'dist', 'build', 'vendor', 'private-poi-state'}
# Hidden files are refused by relative() already.
PRIVATE = re.compile(r'(?i)\.(?:env|pem|key|pfx|p12|kdbx|keystore|jks|db|sqlite3?)$|(?:^|[._-])(?:secrets?|credentials?|passwords?|tokens?)(?:[_-][\w-]*)?(?:\.(?:txt|json|ya?ml|toml|ini|cfg|csv|xml))?$|^id_(?:rsa|ed25519|ecdsa)')
SCHEMA = '''
CREATE TABLE IF NOT EXISTS projects(
    id INTEGER PRIMARY KEY, namespace TEXT NOT NULL, name TEXT NOT NULL, title TEXT NOT NULL, goal TEXT NOT NULL, workflow TEXT, workspace TEXT,
    state TEXT NOT NULL DEFAULT 'open' CHECK(state IN ('open','done','stopped')), source TEXT NOT NULL, created_at INTEGER NOT NULL, UNIQUE(namespace, name));
CREATE TABLE IF NOT EXISTS tasks(
    project INTEGER NOT NULL REFERENCES projects(id), number INTEGER NOT NULL, title TEXT NOT NULL, agent TEXT NOT NULL, task TEXT NOT NULL, needs TEXT NOT NULL, gates TEXT NOT NULL,
    part TEXT, language TEXT, file TEXT, tests TEXT, state TEXT NOT NULL DEFAULT 'todo' CHECK(state IN ('todo','doing','blocked','submitted','accepted')),
    holder TEXT, item TEXT, note TEXT NOT NULL DEFAULT '', PRIMARY KEY(project, number));
CREATE TABLE IF NOT EXISTS history(id INTEGER PRIMARY KEY, project INTEGER NOT NULL REFERENCES projects(id), number INTEGER, at INTEGER NOT NULL, who TEXT NOT NULL, what TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS workspaces(namespace TEXT NOT NULL, name TEXT NOT NULL, folder TEXT NOT NULL, created_at INTEGER NOT NULL, PRIMARY KEY(namespace, name));
CREATE TABLE IF NOT EXISTS kept(id INTEGER PRIMARY KEY, namespace TEXT NOT NULL, workspace TEXT NOT NULL, file TEXT NOT NULL, data BLOB NOT NULL, left_as TEXT NOT NULL, who TEXT NOT NULL, at INTEGER NOT NULL);
'''


class Projects:
    """Uses the database of the workshop, whose items are the results of tasks."""

    def __init__(self, workshop, state):
        self.workshop, self.db, self.namespace = workshop, workshop.db, workshop.namespace
        self.db.executescript(SCHEMA)
        self.workspaces = Workspaces(self.db, self.namespace, state)

    def _change(self, work):
        """Run `work` as one transaction, so that two agents cannot take the same task."""
        self.db.execute('BEGIN IMMEDIATE')
        try:
            result = work()
            self.db.execute('COMMIT')
            return result
        except BaseException:
            self.db.execute('ROLLBACK')
            raise

    def _project(self, name):
        row = self.db.execute('SELECT * FROM projects WHERE namespace=? AND name=?', (self.namespace, slug(name.removeprefix('project:')))).fetchone()
        if row is None:
            known = [item['name'] for item in self.all()]
            raise ValueError(f'no project {name!r}. Projects: {", ".join(known) or "none yet"}')
        return row

    def _task(self, project, number):
        row = self.db.execute('SELECT * FROM tasks WHERE project=? AND number=?', (project['id'], number)).fetchone()
        if row is None:
            raise ValueError(f'{project["name"]} has no task {number}')
        return row

    def _note(self, project, number, who, what):
        self.db.execute('INSERT INTO history(project,number,at,who,what) VALUES(?,?,?,?,?)', (project['id'], number, int(time.time()), who, what))

    def create(self, title, goal, who, agents, languages, workflow=None, workspace=None, parts=None):
        """Start a project, with the tasks of a workflow. `parts` chooses languages, such as {'api': 'go'}."""
        refuse_personal(title, goal)
        title, goal, name = ' '.join(title.split()), goal.strip(), slug(title)[:60].strip('-')
        if not name or len(title) > 120 or not 0 < len(goal) <= 2000:
            raise ValueError('a project needs a title of at most 120 characters with letters or digits, and a goal of at most 2000')
        planned = []
        if workflow:
            item = self.workshop.get(workflow if ':' in workflow else f'workflow:{workflow}')
            if 'steps' not in item['body']:
                raise ValueError(f'{item["ref"]} has no steps, so it cannot start a project')
            if not item['proven']:
                raise ValueError(f'{item["ref"]} has not been reviewed. A person accepts it first: dev workshop accept {item["ref"]}')
            planned = [dict(task) for task in item['body']['steps']]
        known = {task['part'] for task in planned if task['part']}
        if unknown := sorted(set(parts or {}) - known):
            raise ValueError(f'this workflow has no part {unknown[0]!r}. Parts: {", ".join(sorted(known)) or "none"}')
        for task in planned:
            if (chosen := (parts or {}).get(task['part'])) and (language := languages.get(chosen))['name'] != task['language']:
                task['file'] = str(Path(task['file']).with_suffix(language['extension']).as_posix()) if task['file'] else None
                task['language'] = language['name']
        if workspace:
            self.workspaces.folder(workspace)

        def work():
            if self.db.execute('SELECT 1 FROM projects WHERE namespace=? AND name=?', (self.namespace, name)).fetchone():
                raise ValueError(f'there is already a project {name!r}. Choose another title')
            self.db.execute('INSERT INTO projects(namespace,name,title,goal,workflow,workspace,source,created_at) VALUES(?,?,?,?,?,?,?,?)', (self.namespace, name, title, goal, workflow, workspace, who, int(time.time())))
            project = self._project(name)
            self._note(project, None, who, f'started the project{f" from {workflow}" if workflow else ""}')
            for task in planned:
                self._insert(project, task, who, agents, languages)
        self._change(work)
        return self.status(name)

    def _insert(self, project, task, who, agents, languages, tests=None):
        number = self.db.execute('SELECT COALESCE(MAX(number),0)+1 FROM tasks WHERE project=?', (project['id'],)).fetchone()[0]
        if number > TASKS:
            raise ValueError(f'a project can have at most {TASKS} tasks. Split it')
        task = step(task, number)
        refuse_personal(task['title'], task['task'])
        if task['agent'] not in agents:
            raise ValueError(f'no agent named {task["agent"]!r}. Agents: {", ".join(agents)}')
        language = languages.get(task['language'])['name'] if task['language'] else None
        self.db.execute('INSERT INTO tasks(project,number,title,agent,task,needs,gates,part,language,file,tests) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                        (project['id'], number, task['title'], task['agent'], task['task'], json.dumps(task['needs']), json.dumps(task['gates']), task['part'], language, task['file'], tests))
        self._note(project, number, who, f'added "{task["title"]}" for {task["agent"]}')
        return number

    def add(self, name, tasks, who, agents, languages, tests=None):
        """Add tasks to an open project: all of them, or none when one is wrong. Returns their numbers."""
        def work():
            project = self._open(name)
            return [self._insert(project, task, who, agents, languages, tests) for task in tasks]
        return self._change(work)

    def _open(self, name):
        project = self._project(name)
        if project['state'] != 'open':
            raise ValueError(f'{project["name"]} is {project["state"]}')
        return project

    def all(self):
        rows = self.db.execute('''SELECT p.name,p.title,p.goal,p.state,p.workspace,COUNT(t.number) AS tasks,COALESCE(SUM(t.state='accepted'),0) AS accepted,COALESCE(SUM(t.state='submitted'),0) AS submitted
                               FROM projects p LEFT JOIN tasks t ON t.project=p.id WHERE p.namespace=? GROUP BY p.id ORDER BY p.id''', (self.namespace,))
        return [dict(row) for row in rows]

    def gates(self, row):
        """How the result of a task stands now. Read again each time, because a check can be made later."""
        item = self.workshop.get(row['item']) if row['item'] else None
        text = (item['body'].get('text') or item['body'].get('code') or json.dumps(item['body'])) if item else row['note'] if row['state'] in ('submitted', 'accepted') else ''
        found = judge(json.loads(row['gates']), item and item['evidence'], text)
        if item is None and row['state'] not in ('submitted', 'accepted'):
            found = {**found, **({'result': 'waiting: nothing has been handed in yet'} if 'result' in found else {})}
        return {**found, 'owner': 'passed'} if row['state'] == 'accepted' and 'owner' in found else found

    def status(self, name):
        """The whole board: each task with its gates, what can start now, and what waits for the owner."""
        project = self._project(name)
        rows = {row['number']: row for row in self.db.execute('SELECT * FROM tasks WHERE project=? ORDER BY number', (project['id'],))}
        judged = {number: self.gates(row) for number, row in rows.items()}

        def finished(number):
            return rows[number]['state'] == 'accepted' or rows[number]['state'] == 'submitted' and 'owner' not in judged[number] and 'failed' not in judged[number].values()
        tasks = [{'number': number, 'title': row['title'], 'agent': row['agent'], 'state': row['state'], 'needs': json.loads(row['needs']), 'gates': judged[number],
                  **{key: row[key] for key in ('task', 'language', 'file', 'holder', 'item', 'note') if row[key]}} for number, row in rows.items()]
        ready = [number for number, row in rows.items() if row['state'] == 'todo' and all(map(finished, json.loads(row['needs'])))]
        return {**{key: project[key] for key in ('name', 'title', 'goal', 'state', 'workflow', 'workspace') if project[key]}, 'tasks': tasks, 'ready': ready if project['state'] == 'open' else [],
                'for_the_owner': [number for number, row in rows.items() if row['state'] in ('submitted', 'blocked')]}

    def history(self, name, limit=100):
        project = self._project(name)
        return [dict(row) for row in self.db.execute('SELECT number AS task,at,who,what FROM history WHERE project=? ORDER BY id DESC LIMIT ?', (project['id'], limit))][::-1]

    # What agents do

    def update(self, name, number, who, state, note='', item=None):
        """Take a task ('doing'), hand in its result ('submitted'), say why it is stuck ('blocked'), or give it back ('todo')."""
        refuse_personal(note)
        def work():
            project = self._open(name)
            row = self._task(project, number)
            if state == 'doing':
                if row['state'] != 'todo':
                    raise ValueError(f'task {number} is {row["state"]}' + (f', taken by {row["holder"]}' if row['holder'] else ''))
                if number not in self.status(name)['ready']:
                    raise ValueError(f'task {number} needs the results of: {", ".join(map(str, json.loads(row["needs"])))}')
                self.db.execute("UPDATE tasks SET state='doing',holder=?,item=NULL WHERE project=? AND number=?", (who, project['id'], number))
            elif state not in ('submitted', 'blocked', 'todo'):
                raise ValueError('state must be doing, submitted, blocked or todo')
            elif row['state'] != 'doing' or row['holder'] != who:
                raise ValueError(f'take task {number} first, with the state doing' if row['state'] == 'todo' else f'task {number} is {row["state"]}' + (f' by {row["holder"]}' if row['holder'] else ''))
            elif state == 'submitted':
                reference = self._result(row, note, item)
                self.db.execute("UPDATE tasks SET state='submitted',note=?,item=? WHERE project=? AND number=?", (note.strip(), reference, project['id'], number))
                self._note(project, number, who, f'handed in {reference or "a written result"}')
                return
            else:
                if state == 'blocked' and not note.strip():
                    raise ValueError('say in note what is needed to go on')
                self.db.execute('UPDATE tasks SET state=?,note=?,holder=?,item=? WHERE project=? AND number=?', (state, note.strip(), who if state == 'blocked' else None, item, project['id'], number))
            self._note(project, number, who, {'doing': 'took the task', 'blocked': f'is stuck: {note.strip()[:300]}', 'todo': 'gave the task back'}[state])
        self._change(work)
        return next(task for task in self.status(name)['tasks'] if task['number'] == number)

    def _result(self, row, note, item):
        """The exact version that is handed in. A result that fails a gate is refused, with what to do."""
        wanted = json.loads(row['gates'])
        found = self.workshop.get(item) if item else None
        if MACHINE & set(wanted) and found is None:
            raise ValueError('this task is judged by checks, so publish the program with workshop_publish and give its reference as item')
        if found and row['language'] and found['body'].get('language') != row['language']:
            raise ValueError(f'this task asks for {row["language"]}, but {found["ref"]} holds {found["body"].get("language") or "no program"}')
        if found is None and not note.strip():
            raise ValueError('put the result in note, or publish it and give its reference as item')
        text = note if found is None else found['body'].get('text') or found['body'].get('code') or json.dumps(found['body'])
        if failed := [gate for gate, state in judge(wanted, found and found['evidence'], text).items() if state == 'failed']:
            raise ValueError(f'{found["ref"] if found else "the result"} fails: {", ".join(failed)}. Correct it, publish the new version and hand that in')
        return found['ref'] if found else None

    # What only a person's command reaches

    def accept(self, name, numbers, reviewer, why, waive=False, replace=False):
        """A person takes results as good. Files of the project are then written to its workspace."""
        if not reviewer.strip() or not why.strip():
            raise ValueError('a decision needs a name and a reason')
        project, written = self._open(name), []
        rows = [self._task(project, number) for number in numbers]
        for row in rows:
            if row['state'] != 'submitted':
                raise ValueError(f'task {row["number"]} is {row["state"]}, not submitted')
            if not waive and (open_ := {gate: state for gate, state in self.gates(row).items() if gate != 'owner' and state != 'passed'}):
                hint = f' To run its tests: dev workshop check {row["item"]} --run-tests.' if 'tests' in open_ and row['item'] else ''
                raise ValueError(f'task {row["number"]} has open gates: {"; ".join(f"{gate} {state}" for gate, state in open_.items())}.{hint} To accept it anyway, add --waive')
        for row in rows:
            waived = [gate for gate, state in self.gates(row).items() if gate != 'owner' and state != 'passed']
            code = self.workshop.get(row['item'])['body'].get('code') if row['item'] else None
            if project['workspace'] and row['file'] and code:
                written.append(self.workspaces.save(project['workspace'], row['file'], code, reviewer, replace))

            def work(row=row, waived=waived):
                if self.db.execute("UPDATE tasks SET state='accepted' WHERE project=? AND number=? AND state='submitted' AND item IS ?", (project['id'], row['number'], row['item'])).rowcount != 1:
                    raise ValueError(f'task {row["number"]} has just changed. Look at it again')
                self._note(project, row['number'], reviewer, f'accepted it: {why.strip()[:300]}{f" (without {chr(44).join(waived)})" if waived else ""}')
            self._change(work)
            if row['item'] and not waived and self.workshop.get(row['item'])['trust'] == 'unverified':
                self.workshop.vouch(row['item'], reviewer, why)
        return {**self.status(name), **({'written': written} if written else {})}

    def send_back(self, name, number, reviewer, why):
        """Return a task to the queue, whatever its state, with what should be different."""
        if not reviewer.strip() or not why.strip():
            raise ValueError('a decision needs a name and a reason')

        def work():
            project = self._open(name)
            row = self._task(project, number)
            if row['state'] == 'todo':
                raise ValueError(f'task {number} has not been started')
            self.db.execute("UPDATE tasks SET state='todo',holder=NULL,item=NULL,note=? WHERE project=? AND number=?", (f'Sent back: {why.strip()}'[:2000], project['id'], number))
            self._note(project, number, reviewer, f'sent it back: {why.strip()[:300]}')
        self._change(work)
        return self.status(name)

    def set_tests(self, name, number, tests, who):
        """Give a task the PoI Intent that judges it."""
        def work():
            project = self._open(name)
            row = self._task(project, number)
            if not row['language'] or row['state'] not in ('todo', 'blocked'):
                raise ValueError(f'task {number} is {row["state"]}' if row['language'] else f'task {number} does not ask for a program')
            gates = list(dict.fromkeys([*json.loads(row['gates']), 'tests']))
            self.db.execute('UPDATE tasks SET tests=?,gates=? WHERE project=? AND number=?', (tests, json.dumps(gates), project['id'], number))
            self._note(project, number, who, 'gave it tests')
        self._change(work)
        return self.status(name)

    def close(self, name, reviewer, why, stop=False):
        """End a project: done when every task is accepted, or stopped."""
        if not reviewer.strip() or not why.strip():
            raise ValueError('a decision needs a name and a reason')

        def work():
            project = self._open(name)
            left = [row['number'] for row in self.db.execute("SELECT number FROM tasks WHERE project=? AND state!='accepted'", (project['id'],))]
            if left and not stop:
                raise ValueError(f'these tasks are not accepted: {", ".join(map(str, left))}. To end it without them, add --stop')
            self.db.execute('UPDATE projects SET state=? WHERE id=?', ('stopped' if stop else 'done', project['id']))
            self._note(project, None, reviewer, f'{"stopped" if stop else "finished"} the project: {why.strip()[:300]}')
        self._change(work)
        return self.status(name)


class Workspaces:
    """Folders that a person opened to agents. File names follow workshop.relative, so none leads outside."""

    def __init__(self, db, namespace, state):
        self.db, self.namespace, self.state = db, namespace, Path(state).resolve()

    def all(self):
        return [dict(row) for row in self.db.execute('SELECT name,folder FROM workspaces WHERE namespace=? ORDER BY name', (self.namespace,))]

    def folder(self, name):
        row = self.db.execute('SELECT folder FROM workspaces WHERE namespace=? AND name=?', (self.namespace, name.removeprefix('workspace:'))).fetchone()
        if row is None:
            raise ValueError(f'no workspace {name!r}. Workspaces: {", ".join(item["name"] for item in self.all()) or "none yet; a person adds one with: dev workspace add NAME FOLDER"}')
        folder = Path(row['folder'])
        if not folder.is_dir():
            raise ValueError(f'the folder of {name!r} is missing: {folder}')
        return folder

    def add(self, name, folder, files=None):
        """Open a folder to agents. With `files`, those of a starter are put into it, which must be new or empty."""
        folder = Path(folder).resolve()
        if slug(name) != name or len(name) > 60:
            raise ValueError('a workspace name has small letters, digits and dashes, such as my-app')
        if self.db.execute('SELECT 1 FROM workspaces WHERE namespace=? AND name=?', (self.namespace, name)).fetchone():
            raise ValueError(f'there is already a workspace {name!r}')
        if folder == Path(folder.anchor) or Path.home().resolve().is_relative_to(folder):
            raise ValueError(f'{folder} holds more than one project. Name the folder of the project itself')
        if folder.is_relative_to(self.state):
            raise ValueError(f'{folder} is in the state folder, where PoI keeps memory itself')
        if files is None:
            if not folder.is_dir():
                raise ValueError(f'{folder} is not a folder')
        else:
            if folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
                raise ValueError(f'{folder} is not empty. A starter needs a new or empty folder')
            for file, text in files.items():
                path = folder/relative(file)
                path.parent.mkdir(parents=True, exist_ok=True)
                with open(path, 'x', encoding='utf-8', newline='\n') as new:
                    new.write(text)
        self.db.execute('INSERT INTO workspaces VALUES(?,?,?,?)', (self.namespace, name, str(folder), int(time.time())))
        return {'workspace': name, 'folder': str(folder), **({'files': sorted(files)} if files else {})}

    def remove(self, name):
        """Close the folder to agents. Its files stay."""
        if self.db.execute('DELETE FROM workspaces WHERE namespace=? AND name=?', (self.namespace, name)).rowcount != 1:
            raise ValueError(f'no workspace {name!r}')
        return {'closed': name}

    def _path(self, name, file):
        folder, file = self.folder(name), relative(file)
        path = folder/file
        if PRIVATE.search(path.name):
            raise ValueError(f'{file} may hold a secret or a database, so agents cannot use it')
        # A link or junction inside the folder could still lead out of it.
        if path.is_symlink() or not path.resolve().is_relative_to(folder.resolve()):
            raise ValueError(f'{file} leads out of the workspace')
        if path.resolve().is_relative_to(self.state):
            raise ValueError(f'{file} is in the state folder, where PoI keeps memory itself')
        return file, path

    def exists(self, name, file):
        return self._path(name, file)[1].exists()

    def files(self, name):
        """Names and sizes, without hidden, private and generated files."""
        folder, found = self.folder(name), []
        for here, folders, names in os.walk(folder):
            folders[:] = sorted(item for item in folders if not item.startswith('.') and item.lower() not in SKIPPED and not (Path(here)/item).is_symlink() and (Path(here)/item).resolve() != self.state)
            for item in sorted(names):
                path = Path(here)/item
                if item.startswith('.') or PRIVATE.search(item) or path.is_symlink():
                    continue
                if len(found) == LISTED:
                    return {'files': found, 'more': True}
                found.append({'file': path.relative_to(folder).as_posix(), 'bytes': path.stat().st_size})
        return {'files': found}

    def read(self, name, file):
        file, path = self._path(name, file)
        if not path.is_file():
            raise ValueError(f'{file} does not exist in this workspace')
        if path.stat().st_size > FILE:
            raise ValueError(f'{file} is larger than {FILE} bytes')
        data = path.read_bytes()
        try:
            text = data.decode('utf-8-sig')
        except UnicodeDecodeError:
            raise ValueError(f'{file} is not UTF-8 text') from None
        return {'file': file, 'sha256': _digest(data), 'text': text.replace('\r\n', '\n')}

    def write(self, name, file, text, who, replaces=None):
        """Write a file. Replacing one needs the sha256 that read() gave, so that nobody's change is lost."""
        file, path = self._path(name, file)
        refuse_personal(text)
        if SECRET.search(text):
            raise ValueError('the text holds what looks like a password or key. Read it from the environment instead')
        old = path.read_bytes() if path.is_file() else None
        if old is not None and replaces != _digest(old):
            raise ValueError(f'{file} exists{" and has changed since you read it" if replaces else ""}. Read it first and give its sha256 as replaces')
        if old is None and (path.exists() or replaces):
            raise ValueError(f'{file} is a folder' if path.exists() else f'{file} no longer exists')
        # Keep the line ends and the mark of the file, or every line would count as changed.
        data = text.replace('\r\n', '\n').encode('utf-8')
        if old is not None:
            data = (b'\xef\xbb\xbf' if old.startswith(b'\xef\xbb\xbf') else b'') + (data.replace(b'\n', b'\r\n') if b'\r\n' in old else data)
        if len(data) > FILE:
            raise ValueError(f'a file can have at most {FILE} bytes')
        if old == data:
            return {'file': file, 'sha256': _digest(data), 'unchanged': True}
        path.parent.mkdir(parents=True, exist_ok=True)
        if old is None:
            with open(path, 'xb') as new:
                new.write(data)
        else:
            self.db.execute('INSERT INTO kept(namespace,workspace,file,data,left_as,who,at) VALUES(?,?,?,?,?,?,?)', (self.namespace, name, file, old, _digest(data), who, int(time.time())))
            self.db.execute('DELETE FROM kept WHERE namespace=? AND workspace=? AND file=? AND id NOT IN (SELECT id FROM kept WHERE namespace=? AND workspace=? AND file=? ORDER BY id DESC LIMIT ?)',
                            (self.namespace, name, file) * 2 + (KEPT,))
            _replace(path, data)
        return {'file': file, 'sha256': _digest(data), **({'replaced': True} if old is not None else {'new': True})}

    def save(self, name, file, text, who, replace=False):
        """Write for a person, who may replace a file without having read it here."""
        path = self._path(name, file)[1]
        if path.is_file() and not replace and path.read_bytes().replace(b'\r\n', b'\n') != text.replace('\r\n', '\n').encode('utf-8'):
            raise ValueError(f'{file} exists in {self.folder(name)} and is different. Compare them, then add --replace; the old version can be brought back with: dev workspace undo {name} {file}')
        return self.write(name, file, text, who, _digest(path.read_bytes()) if path.is_file() else None)

    def undo(self, name, file):
        """Bring back the version before the last change, unless the file was changed elsewhere since."""
        file, path = self._path(name, file)
        row = self.db.execute('SELECT * FROM kept WHERE namespace=? AND workspace=? AND file=? ORDER BY id DESC LIMIT 1', (self.namespace, name, file)).fetchone()
        if row is None:
            raise ValueError(f'there is no earlier version of {file}')
        if path.is_file() and _digest(path.read_bytes()) != row['left_as']:
            raise ValueError(f'{file} was changed after that by another program. Move it away first if the earlier version should come back')
        _replace(path, row['data'])
        self.db.execute('DELETE FROM kept WHERE id=?', (row['id'],))
        return {'file': file, 'sha256': _digest(row['data']), 'restored': True}


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _replace(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_name(f'{path.name}.{uuid.uuid4().hex}.tmp')
    try:
        new.write_bytes(data)
        os.replace(new, path)
    finally:
        new.unlink(missing_ok=True)
