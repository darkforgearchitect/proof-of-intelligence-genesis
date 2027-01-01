"""The commands of `python -m poi_node.dev` for the workshop, projects, workspaces, workstations, packages and the agent stack.

Everything that decides something or starts a program is here and not among the tools of agents.
"""
from __future__ import annotations
import json
from pathlib import Path
from . import documents, intent as intents, market, stack
from .workshop import KINDS, QUALITY

COMMANDS = ('workshop', 'project', 'workspace', 'station', 'package', 'market', 'stack')


def add_parsers(commands):
    workshop = commands.add_parser('workshop', help='find, check, run and accept what agents can reuse').add_subparsers(dest='action', required=True)
    find = workshop.add_parser('list', help='list proven items, or search them')
    find.add_argument('question', nargs='?', default='')
    find.add_argument('--kind', choices=(*KINDS, 'project', 'workspace'))
    find.add_argument('--unproven', action='store_true', help='also show items that nobody has tested or reviewed')
    shown = workshop.add_parser('show', help='show one item with its content')
    shown.add_argument('ref')
    shown.add_argument('--out', metavar='PATH', help='save the program to a new file, or the files of a framework to a new folder')
    publish = workshop.add_parser('publish', help='save something of yours for every agent')
    publish.add_argument('kind', choices=tuple(KINDS))
    publish.add_argument('title')
    publish.add_argument('--summary', required=True)
    publish.add_argument('--code', metavar='FILE')
    publish.add_argument('--language', help='needed when the extension does not tell')
    publish.add_argument('--tests', metavar='FILE', help='a PoI Intent with tests')
    publish.add_argument('--details', metavar='FILE', help='the text, instructions, steps, matrix or files; see WORKSHOP.md')
    publish.add_argument('--imports', default='', help='other modules of the same project that the code imports')
    check = workshop.add_parser('check', help='compile, scan and test an item, and keep the result')
    check.add_argument('ref')
    check.add_argument('--run-tests', action='store_true', help='run the program on its tests. It runs with your rights, not in a sandbox')
    check.add_argument('--no-scanners', action='store_true')
    run = workshop.add_parser('run', help='run a built-in or accepted program. It runs with your rights, not in a sandbox')
    run.add_argument('ref')
    run.add_argument('inputs', nargs='*', metavar='NAME=VALUE', help='repeat a name for a list')

    def decision(command):
        command.add_argument('--reviewer', required=True, help='your name')
        command.add_argument('--why', required=True, help='what you checked')
        return command
    for name, text in (('accept', 'vouch for one version. An agent joins the team, and a tool may be run'), ('retire', 'take one version out of use')):
        decision(workshop.add_parser(name, help=text)).add_argument('ref')

    project = commands.add_parser('project', help='plan work, let agents do it, and accept the results').add_subparsers(dest='action', required=True)
    project.add_parser('list')
    new = project.add_parser('new', help='start a project')
    new.add_argument('title')
    new.add_argument('--goal', required=True)
    new.add_argument('--workflow', help='such as full-stack-app; see: workshop list --kind workflow. Without one, use "project plan" or "project task"')
    new.add_argument('--workspace', help='where accepted files are saved')
    new.add_argument('--language', action='append', default=[], metavar='PART=LANGUAGE', help='e.g. api=go; repeat for more')

    def named(name, text):
        command = project.add_parser(name, help=text)
        command.add_argument('name')
        return command
    named('show', 'show the board')
    named('history', 'show who did what')
    named('plan', 'let the project manager propose tasks for a project that has none')
    task = named('task', 'add a task')
    task.add_argument('title')
    task.add_argument('--agent', required=True)
    task.add_argument('--do', required=True, help='what to make')
    task.add_argument('--needs', type=int, nargs='*', default=[], help='numbers of earlier tasks')
    task.add_argument('--gate', action='append', default=[], choices=tuple(QUALITY))
    task.add_argument('--language')
    task.add_argument('--file', help='where the program belongs in the workspace')
    task.add_argument('--tests', metavar='FILE', help='a PoI Intent that judges the program')
    tests = named('tests', 'give a task the PoI Intent that judges it')
    tests.add_argument('task', type=int)
    tests.add_argument('file')
    work = named('work', 'let the local agents do the tasks that are ready, one at a time')
    work.add_argument('--tasks', type=int, metavar='N', help='stop after N tasks')
    work.add_argument('--run-tests', action='store_true', help='run programs on the tests of their task. They run with your rights, not in a sandbox')
    accept = decision(named('accept', 'take results as good, and save their files in the workspace'))
    accept.add_argument('tasks', type=int, nargs='+')
    accept.add_argument('--waive', action='store_true', help='accept although a gate is open')
    accept.add_argument('--replace', action='store_true', help='replace files that are different in the workspace')
    decision(named('back', 'send a task back with what should be different')).add_argument('task', type=int)
    decision(named('close', 'end a project')).add_argument('--stop', action='store_true', help='end it although tasks are open')

    workspace = commands.add_parser('workspace', help='choose the folders that agents may use').add_subparsers(dest='action', required=True)
    workspace.add_parser('list')
    add = workspace.add_parser('add', help='open a folder to agents')
    add.add_argument('name')
    add.add_argument('folder')
    add.add_argument('--starter', help='fill a new folder from a framework, e.g. full-stack-python')
    for name, text in (('files', 'list what agents can see'), ('remove', 'close it to agents; the files stay')):
        workspace.add_parser(name, help=text).add_argument('name')
    undo = workspace.add_parser('undo', help='bring back the version of a file before the last change')
    undo.add_argument('name')
    undo.add_argument('file')

    station = commands.add_parser('station', help='make and use virtual workstations: folders with a tech stack, tools, agents and a plan').add_subparsers(dest='action', required=True)
    station.add_parser('options', help='show what can be chosen, and what is installed here')
    station.add_parser('list')
    new = station.add_parser('new', help='make a workstation in a new folder')
    new.add_argument('name')
    new.add_argument('folder')
    new.add_argument('--stack', default='blank', help='start from this stack, e.g. full-stack-python')
    new.add_argument('--goal', help='also start a project with this goal')
    change = station.add_parser('change', help='change what it has; files and project stay')
    change.add_argument('name')
    for parser in (new, change):
        for field in ('languages', 'tools', 'agents', 'packages'):
            parser.add_argument(f'--{field}', help='"+name -name" changes the list, "name name" replaces it, "none" empties it. Write it with =, such as --languages="+go -html"')
    for field in ('workflow', 'starter'):
        new.add_argument(f'--{field}', help='another one, or none')
    for name, text in (('show', 'show its stack, tools, commands and project'), ('remove', 'close it to agents; the files stay')):
        station.add_parser(name, help=text).add_argument('name')
    start = station.add_parser('run', help='run one of its commands, such as python-test. It runs with your rights, not in a sandbox')
    start.add_argument('name')
    start.add_argument('station_command', metavar='command')
    setup = station.add_parser('setup', help='show the Python packages it needs')
    setup.add_argument('name')
    setup.add_argument('--install', action='store_true', help='download them from PyPI into the folder .venv of the workstation')

    package = commands.add_parser('package', help='fill document packages: company, patent, contracts, security test, token launch, business plan').add_subparsers(dest='action', required=True)
    asked = package.add_parser('facts', help='save the questions of a package as a file to fill in')
    asked.add_argument('ref', help='e.g. delaware-c-corporation')
    asked.add_argument('--out', required=True, metavar='FILE')
    fill = package.add_parser('fill', help='write its documents as drafts')
    fill.add_argument('ref')
    fill.add_argument('facts', metavar='FILE')
    fill.add_argument('--workspace', required=True)
    fill.add_argument('--folder', default='documents', help='new folder in the workspace (default %(default)s)')
    fill.add_argument('--blanks', action='store_true', help='leave visible blanks where facts are missing')
    fill.add_argument('--html', action='store_true', help='also write pages that can be printed')
    commands.add_parser('market', help='ask CoinGecko what the crypto market shows now').add_argument('view', nargs='?', default='trending', choices=tuple(market.VIEWS))

    commands.add_parser('stack', help='show the agents of a software project with their models').add_argument('--setup', action='store_true', help='make each group a swarm, such as #build')


def read(path):
    return Path(path).read_text('utf-8-sig') if path else None


def workshop(service, args):
    shop = service.workshop
    if args.action == 'list':
        return service.workshop_search(args.question, args.kind, args.unproven, 500)
    if args.action == 'show':
        item = service.workshop_get(args.ref)
        if not args.out:
            return item
        content, out = item['content'], Path(args.out)
        files = content.get('files') or ({'': content['code']} if 'code' in content else None)
        if files is None:
            raise ValueError(f'{item["ref"]} holds no files')
        if any((out/name).exists() for name in files):
            raise ValueError(f'{out} already exists')
        for name, text in files.items():
            path = out/name if name else out
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, 'x', encoding='utf-8', newline='\n') as new:
                new.write(text)
        return {'ref': item['ref'], 'trust': item['trust'], 'saved': str(out)}
    if args.action == 'publish':
        language = args.language or (Path(args.code).suffix if args.code else None)
        return shop.publish(args.kind, args.title, args.summary, service.agent, service.languages, language, read(args.code), read(args.tests), read(args.details), args.imports)
    if args.action == 'check':
        return shop.check(args.ref, service.languages, args.run_tests, not args.no_scanners)
    if args.action == 'run':
        return shop.run(args.ref, inputs(shop.get(args.ref), args.inputs), service.languages)
    return shop.accept(args.ref, args.reviewer, args.why, service.personas) if args.action == 'accept' else shop.retire(args.ref, args.reviewer, args.why)


def inputs(item, given):
    """NAME=VALUE texts as the types that the program asks for."""
    if 'tests' not in item['body']:
        raise ValueError(f'{item["ref"]} is not a program with inputs')
    kinds, found = intents.parse(item['body']['tests'])['inputs'], {}
    for text in given:
        name, sign, value = text.partition('=')
        if not sign or name not in kinds:
            raise ValueError(f'write inputs as NAME=VALUE. Inputs: {", ".join(f"{name} ({kind})" for name, kind in kinds.items())}')
        found.setdefault(name, []).append(intents.decode(value, kinds[name].removeprefix('list of ')))
    if several := [name for name, values in found.items() if len(values) > 1 and not kinds[name].startswith('list')]:
        raise ValueError(f'{several[0]} takes one value')
    return {name: values if kinds[name].startswith('list') else values[0] for name, values in found.items()} | {name: [] for name, kind in kinds.items() if kind.startswith('list') and name not in found}


def project(service, args, crew, say):
    projects, agents = service.projects, [persona['name'] for persona in service.personas.all()]
    if args.action == 'list':
        return {'projects': projects.all()}
    if args.action == 'new':
        parts = dict(item.partition('=')[::2] for item in args.language)
        if '' in parts.values():
            raise ValueError('write --language as PART=LANGUAGE, such as api=go')
        return projects.create(args.title, args.goal, service.agent, agents, service.languages, args.workflow, args.workspace, parts)
    if args.action == 'task':
        given = {'title': args.title, 'agent': args.agent, 'task': args.do, 'needs': args.needs, 'gates': args.gate or (['compiles', 'secure'] if args.language else ['result']) + (['tests'] if args.tests else []), 'language': args.language, 'file': args.file}
        projects.add(args.name, [given], service.agent, agents, service.languages, intent_text(args.tests))
        return projects.status(args.name)
    if args.action in ('plan', 'work'):
        speakers = crew()
        speakers.need('project-manager')
        return stack.plan(service, speakers, args.name) if args.action == 'plan' else stack.work(service, speakers, args.name, args.tasks, args.run_tests, say)
    return {'show': lambda: projects.status(args.name), 'history': lambda: {'history': projects.history(args.name)}, 'tests': lambda: projects.set_tests(args.name, args.task, intent_text(args.file), service.agent),
            'accept': lambda: projects.accept(args.name, args.tasks, args.reviewer, args.why, args.waive, args.replace), 'back': lambda: projects.send_back(args.name, args.task, args.reviewer, args.why),
            'close': lambda: projects.close(args.name, args.reviewer, args.why, args.stop)}[args.action]()


def intent_text(path):
    """The text of an intent file, checked now rather than when the work starts."""
    text = read(path)
    if text is not None and not intents.parse(text)['tests']:
        raise ValueError(f'{path} holds no [[tests]]')
    return text


def workspace(service, args):
    spaces = service.projects.workspaces
    if args.action == 'add':
        files = None
        if args.starter:
            item = service.workshop.get(args.starter if ':' in args.starter else f'framework:{args.starter}')
            if 'files' not in item['body'] or not item['proven']:
                raise ValueError(f'{item["ref"]} ' + ('has not been reviewed. Look at it, then: dev workshop accept' if 'files' in item['body'] else 'holds no files'))
            files = item['body']['files']
        return spaces.add(args.name, args.folder, files)
    return {'list': lambda: {'workspaces': spaces.all()}, 'files': lambda: spaces.files(args.name), 'remove': lambda: spaces.remove(args.name), 'undo': lambda: spaces.undo(args.name, args.file)}[args.action]()


CHOICES = ('languages', 'tools', 'agents', 'packages')


def station(service, args):
    stations = service.stations
    chosen = {field: value for field in (*CHOICES, 'workflow', 'starter') if (value := getattr(args, field, None)) is not None}
    return {'options': stations.options, 'list': lambda: {'workstations': stations.all()}, 'new': lambda: stations.create(args.name, args.folder, service.agent, args.stack, args.goal, **chosen), 'change': lambda: stations.change(args.name, **chosen),
            'show': lambda: stations.show(args.name), 'remove': lambda: stations.remove(args.name), 'run': lambda: stations.run(args.name, args.station_command, service.agent), 'setup': lambda: stations.setup(args.name, args.install)}[args.action]()


def package(service, args):
    if args.action == 'fill':
        try:
            facts = json.loads(read(args.facts))
        except ValueError as error:
            raise ValueError(f'{args.facts} is not valid JSON: {error}') from None
        return service.fill(args.ref, args.workspace, {name: value for name, value in facts.items() if not name.startswith('_')} if isinstance(facts, dict) else facts, args.folder, args.blanks, args.html)
    item = service.workshop.get(args.ref if ':' in args.ref else f'package:{args.ref}')
    if 'fields' not in item['body']:
        raise ValueError(f'{item["ref"]} is not a package')
    asked = {'_read_me': 'Write each answer between the quotation marks. Leave out Social Security numbers: PoI refuses them. Keep this file out of Git.',
             '_questions': {name: field['ask'] + (f'. Example: {field["example"]}' if 'example' in field else '') for name, field in item['body']['fields'].items()}, **documents.questions(item['body'])}
    try:
        with open(args.out, 'x', encoding='utf-8', newline='\n') as new:
            json.dump(asked, new, indent=2, ensure_ascii=False)
    except FileExistsError:
        raise ValueError(f'{args.out} exists and may hold your answers. Name another file') from None
    return {'package': item['ref'], 'saved': args.out, 'next': f'dev package fill {args.ref} {args.out} --workspace NAME', 'review': item['body']['review']}


def perform(service, args, crew, say):
    """Return what a command shows, and whether it ended well."""
    if args.command == 'workshop':
        shown = workshop(service, args)
        return shown, not (args.action == 'check' and shown['verdict'] == 'failed')
    if args.command == 'project':
        shown = project(service, args, crew, say)
        return shown, not (args.action == 'work' and any(item['state'] == 'blocked' for item in shown['done']))
    if args.command == 'workspace':
        return workspace(service, args), True
    if args.command == 'station':
        shown = station(service, args)
        return shown, not (args.action == 'run' and shown['state'] != 'passed')
    if args.command == 'package':
        return package(service, args), True
    if args.command == 'market':
        return market.snapshot(args.view), True
    return {**(stack.set_up(service) if args.setup else {}), **stack.overview(service, crew())}, True


def host_tested(service, intent_path, intent, done):
    """Keep a program that passed the tests of its intent, so that every agent can use it again."""
    if (done['report'].get('tests') or {}).get('state') != 'passed' or done['report']['verdict'] != 'passed':
        return None
    title = f'{intent["name"]} in {done["language"]}'
    saved = service.workshop.publish('algorithm', title, ' '.join(intent['goal'].split())[:500], service.agent, service.languages, done['language'], done['code'], read(intent_path), compile_=False)
    service.workshop.record(saved['ref'], done['report'])
    return saved['ref']
