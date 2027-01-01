"""Write and check code, do tasks and talk with agents using local models, from the command line.

    python -m poi_node.dev --chat-model gemma4:e2b write "Count the words in a file" --language rust
"""
from __future__ import annotations
import argparse
import json
import os
import shlex
import sqlite3
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from . import hardware, intent as intents, project, tasks, team as teams, trial, tuner, workshop_cli
from .developer import build, develop
from .health import health
from .languages import Languages, checker, version
from .lounge import USER, Lounge, summary
from .memory_service import MemoryService
from .ollama import CONTEXT, DEFAULT_URL, Ollama, OllamaError
from .verifier import verify


def build_parser():
    parser = argparse.ArgumentParser(prog='python -m poi_node.dev', description='PoI Dynamic Developer and Agent Lounge')
    parser.add_argument('--state', default='private-poi-state', help='state directory (keep outside Git)')
    parser.add_argument('--namespace', default='default')
    parser.add_argument('--chat-model', help='Ollama model that speaks for every agent, e.g. gemma4:e2b (default: the model of each agent, else the tuned one)')
    parser.add_argument('--context', type=int, help=f'tokens the model can see at once (default: tuned, else {CONTEXT})')
    parser.add_argument('--ollama-url', default=DEFAULT_URL)
    commands = parser.add_subparsers(dest='command', required=True)
    languages = commands.add_parser('languages', help='list languages, show one, or add your own')
    languages.add_argument('name', nargs='?')
    languages.add_argument('--add', metavar='NAME', help='add or replace a language')
    languages.add_argument('--remove', metavar='NAME')
    languages.add_argument('--title', default='')
    languages.add_argument('--extension', default='', help='e.g. .zig')
    languages.add_argument('--check', metavar='COMMAND', help='command that compiles or checks one file, e.g. "zig ast-check {file}"')
    languages.add_argument('--use', default='', help='what the language is good for')
    languages.add_argument('--guide', metavar='FILE', help='text file with one rule per line')
    languages.add_argument('--example', metavar='FILE', help='a small correct program')
    languages.add_argument('--install', default='', help='how to install the tool')
    languages.add_argument('--docs', default='')

    def checks(command):
        command.add_argument('--run-tests', action='store_true', help='run the program on the tests of the intent. It runs with your rights, not in a sandbox')
        command.add_argument('--no-scanners', action='store_true', help='skip Slither and Bandit')
        return command

    def rules(command):
        command.add_argument('--rules', metavar='PATH', help='AGENTS.md of a project, or the folder that holds it')
        return command
    check = checks(commands.add_parser('verify', help='compile a file, find names that do not exist, scan it, and test it against an intent'))
    check.add_argument('file', nargs='+', help='several files are checked at the same time')
    check.add_argument('--language', help='needed when the extension does not tell')
    check.add_argument('--intent', metavar='FILE')
    write = rules(checks(commands.add_parser('write', help='let the model write a program and repair it until the tools accept it')))
    write.add_argument('task')
    write.add_argument('--language')
    write.add_argument('--out', metavar='FILE', help='save the code to a new file')
    make = rules(checks(commands.add_parser('build', help='write one intent in one or more languages')))
    make.add_argument('intent')
    make.add_argument('--language', action='append', default=[], help='repeat for more; replaces the list in the intent')
    make.add_argument('--out', metavar='FOLDER', help='save each program in this folder')
    show_ = commands.add_parser('lounge', help='show group messages, lessons, agents and swarms')
    show_.add_argument('--limit', type=int, default=20)
    say = commands.add_parser('say', help='talk with one or more agents and swarms')
    say.add_argument('text')
    say.add_argument('--to', required=True, help='names separated by commas, e.g. assistant,engineer or "#review"')
    say.add_argument('--turns', type=int, default=1, choices=(1, 2, 3), help='times each agent speaks, so that they can answer each other')
    say.add_argument('--thread', type=int, help='continue this conversation')
    swarm = commands.add_parser('swarm', help='define a named group of agents; without members it ends')
    swarm.add_argument('name')
    swarm.add_argument('members', nargs='*')
    commands.add_parser('host', help='answer messages that outside agents send to personas and swarms, until Ctrl+C')
    lesson = commands.add_parser('lesson', help='share a lesson with every agent')
    lesson.add_argument('title')
    lesson.add_argument('text')
    lesson.add_argument('--language')
    task = rules(commands.add_parser('task', help='do a task on this computer; you approve every command before it runs'))
    task.add_argument('task')
    task.add_argument('--folder', default='.', help='where commands start (default: here)')
    team = commands.add_parser('team', help='show or choose which model speaks for which agent')
    team.add_argument('agents', nargs='*', help='agents to give a model; "default" means every agent without its own')
    team.add_argument('--model', help='the model for these agents')
    team.add_argument('--clear', action='store_true', help='take the model of these agents away again')
    attempt = commands.add_parser('trial', help='let models do the same small tasks, and see which is best at what')
    attempt.add_argument('models', nargs='*', help='default: every installed chat model that fits in memory')
    attempt.add_argument('--language', action='append', default=[], help=f'repeat for more (default: {", ".join(trial.LANGUAGES)}, where installed)')
    attempt.add_argument('--run-tests', action='store_true', help='run the programs on tests. They run with your rights, not in a sandbox')
    attempt.add_argument('--again', action='store_true', help='also try models that already have a result')
    attempt.add_argument('--assign', action='store_true', help='give the agents the models that did best')
    tune = commands.add_parser('tune', help='measure models and settings on this computer and keep the best')
    tune.add_argument('--show', action='store_true', help='show the current settings, measurements and changes')
    tune.add_argument('--reset', action='store_true', help='forget them and use automatic settings')
    tune.add_argument('--team', action='store_true', help='measure every model of the team')
    workshop_cli.add_parsers(commands)
    check_up = commands.add_parser('health', help='check memory, disk, databases and Ollama')
    check_up.add_argument('--repair', action='store_true', help='make the repairs that are safe')
    check_up.add_argument('--watch', type=int, metavar='SECONDS', help='repeat until Ctrl+C, and show changes only')
    check_up.add_argument('--tune', action='store_true', help='with --watch: measure settings again when something changed and no model is in use')
    return parser


def show(value):
    print(json.dumps(value, indent=2), flush=True)  # ASCII: Windows consoles may not be UTF-8


def languages(service, args):
    store = service.languages
    if args.remove:
        store.remove(args.remove)
        return {'removed': args.remove}
    if args.add:
        command = [part.strip('"') for part in shlex.split(args.check, posix=os.name != 'nt')] if args.check else None
        texts = [Path(name).read_text('utf-8-sig') if name else '' for name in (args.guide, args.example)]
        store.add(args.add, args.title, args.extension, command, args.use, texts[0].splitlines(), texts[1], args.install, args.docs)
    if name := args.add or args.name:
        found = store.get(name)
        return {**service.language_guide(name), 'installed': version(found), 'install': found['install']}
    return {item['name']: {'title': item['title'], 'installed': (checker(item) or {}).get('tool'), **({} if checker(item) else {'install': item['install']})} for item in store.all()}


def result(done, saved=None):
    """What is worth reading first: verdict, code, then the details."""
    if done['code'] is None:
        return {'reply': done['reply']}
    return {'language': done['language'], 'summary': summary(done['report']), 'verdict': done['report']['verdict'], 'meaning': done['report']['meaning'], 'attempts': done['tries'],
            **({'saved': str(saved)} if saved else {'code': done['code']}), 'report': done['report'], 'lessons_saved': done['lessons'], 'memory_used': done['used']}


def save(path, code):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'x', encoding='utf-8', newline='\n') as file:  # never replace a file
        file.write(code)
    return path


def crew(args):
    """The models of the agents, with tuned settings that fit the memory that is free now. --chat-model speaks for all."""
    return teams.Team(args.state, args.ollama_url, args.context, args.chat_model, say=note)


def project_rules(args):
    return project.load(args.rules) if args.rules else ''


def note(text):
    print(text, file=sys.stderr, flush=True)


def write(service, args):
    rules = project_rules(args)
    if args.out and Path(args.out).exists():
        raise ValueError(f'{args.out} already exists')
    wanted = args.language or (service.languages.find(Path(args.out).suffix) or {}).get('name') if args.out else args.language
    wanted = wanted or (service.languages.mentioned(args.task) or {}).get('name')
    ollama, model = crew(args).of('developer')
    done = develop(service, service.languages, ollama, model, args.task, wanted, scanners=not args.no_scanners, rules=rules)
    show(result(done, save(Path(args.out), done['code']) if args.out and done['code'] else None))
    return done['report'] is None or done['report']['verdict'] != 'failed'


def make(service, args):
    wanted, rules = intents.load(args.intent), project_rules(args)
    ollama, model = crew(args).of('developer')
    verdicts = []
    for done in build(service, service.languages, ollama, model, wanted, args.language, run_tests=args.run_tests, scanners=not args.no_scanners, rules=rules):
        language = service.languages.get(done['language']) if done['language'] else None
        name = ''.join(letter if letter.isalnum() else '_' for letter in wanted['name'].lower())
        shown = result(done, save(Path(args.out)/f'{name}_{language["name"]}{language["extension"]}', done['code']) if args.out and language else None)
        hosted = workshop_cli.host_tested(service, args.intent, wanted, done) if language else None
        show({**shown, **({'workshop': hosted} if hosted else {})})
        verdicts.append(done['report']['verdict'] if done['report'] else 'failed')
    return 'failed' not in verdicts


def beside(path):
    """Python modules in the folder of a file and the one above it, which the file may import."""
    if path.suffix != '.py':
        return ()
    here = path.resolve().parent
    return sorted({item.stem for folder in (here, here.parent) for item in folder.glob('*.py') if item.stem.isidentifier()} | {item.parent.name for folder in (here, here.parent) for item in folder.glob('*/__init__.py')} - {path.stem})


def check(service, args):
    intent = intents.load(args.intent) if args.intent else None

    def one(name):
        path = Path(name)
        with Languages(args.state) as store:  # SQLite connections belong to one thread
            return verify(store, args.language or path.suffix, path.read_text('utf-8-sig'), intent, args.run_tests, not args.no_scanners, beside(path))
    with ThreadPoolExecutor(min(len(args.file), hardware.workers())) as pool:
        reports = dict(zip(args.file, pool.map(one, args.file)))
    show(reports if len(reports) > 1 else reports[args.file[0]])
    return all(report['verdict'] != 'failed' for report in reports.values())


def task(service, args):
    rules = project_rules(args)
    if not sys.stdin.isatty():
        raise ValueError('a task needs you at the keyboard to approve each command')

    def approve(command, why, risks):
        print(f'\n{tasks.visible(why)}\n\n    {tasks.visible(command)}\n')
        if risks:
            print('Look closely, this may be a command that ' + '; '.join(risks) + '.')
        try:
            answer = input('Run it? "yes", "stop", or say what to do instead: ' if risks else 'Run it? [y] yes, [s] stop, or say what to do instead: ').strip()
        except (EOFError, KeyboardInterrupt):
            return 'stop'
        known = {'yes': 'yes', 's': 'stop', 'stop': 'stop', 'n': '', 'no': '', **({} if risks else {'y': 'yes'})}
        return known.get(answer.lower(), answer)
    ollama, model = crew(args).of('engineer')
    done = tasks.perform(service, ollama, model, args.task, args.folder, approve, lambda text: print(text, flush=True), rules=rules)
    print(f'\n{done["state"].capitalize()}: {tasks.visible(done["result"])}\n{len(done["ran"])} commands ran, {done["refused"]} refused.' + (' The model can misread output, so check its answer against what is shown above.' if done['ran'] else ''))
    return done['state'] == 'done'


def tune(args):
    if args.reset:
        tuner.write(args.state, {**tuner.read(args.state), 'chosen': None, 'models': {}, 'measured': []})
        tuner.record(args.state, 'back to automatic settings', 'you asked for it')
    if args.show or args.reset:
        return tuner.read(args.state)
    note('Measuring. This takes some minutes for each model and keeps the processor busy; close heavy programs first.')
    if args.team:
        return tune_team(args)
    return tuner.Tuner(args.state, Ollama(args.ollama_url, 600), note).tune(args.chat_model)


def tune_team(args):
    crew, client = teams.Team(args.state, args.ollama_url, say=note), Ollama(args.ollama_url, 600)
    models = list(dict.fromkeys(crew.agents.values()))
    if args.chat_model or not models:
        raise ValueError('leave --chat-model out with --team' if args.chat_model else 'no agent has a model of its own yet; see "team" and "trial"')
    done = {}
    for name in models:
        crew.make_room(client, name)
        found = tuner.Tuner(args.state, Ollama(args.ollama_url, 600), note).tune(name, default=False)
        done[name] = {**found['chosen'], 'why': found['why'], 'minutes': found['minutes']}
    return done


def team(service, args):
    if args.agents and bool(args.model) == args.clear:
        raise ValueError('say which model they get with --model, or take it away with --clear')
    if not args.agents and (args.model or args.clear):
        raise ValueError('name the agents, e.g. team developer engineer --model NAME')
    ollama = Ollama(args.ollama_url)
    if args.agents:
        teams.assign(args.state, ollama, [name for item in args.agents for name in item.split(',') if name], args.model)
    return teams.overview(args.state, ollama)


def attempt(service, args):
    if args.chat_model:
        raise ValueError('name the models after "trial" instead of with --chat-model')
    note('Trying models on the same tasks. This can take a long time on a laptop. Each result is kept, so you can stop with Ctrl+C and go on later.')
    done = trial.run(args.state, args.ollama_url, service.languages, args.models, args.language, args.run_tests, args.again, args.context, note)
    if args.assign and done['results']:
        document = teams.read(args.state)
        document['agents'].update(done['best'])
        teams.write(args.state, document)
    # Without the key: it only serves to recognise a result that can be used again.
    return {**done, 'results': {name: {field: value for field, value in item.items() if field != 'key'} for name, item in done['results'].items()}, 'assigned': bool(args.assign and done['results']),
            'meaning': f'Only {len(trial.TASKS) * len(done["languages"])} programs and {len(trial.QUESTIONS)} questions: a difference of one or two says little. ' + ('' if args.run_tests else 'Programs were compiled, not run: add --run-tests to judge what they do.')}


def check_up(args):
    client, name = tuner.tuned(args.state, args.chat_model, args.context, args.ollama_url)
    if args.watch is None:
        found = health(args.state, client, name, args.repair)
        try:
            found['tuning'] = tuner.needs_tuning(args.state, client, args.chat_model) or 'up to date'
        except OllamaError:
            pass  # already reported by the check
        show(found)
        return found['ok']
    shown = None
    while True:
        found = health(args.state, client, None, args.repair)  # asks no model, so that it can be unloaded
        current = [(item['check'], item['state']) for item in found['checks']]
        if current != shown:
            show(found)
            shown = current
        try:
            if args.tune and tuner.idle(client) and (why := tuner.needs_tuning(args.state, client, args.chat_model)):
                note(f'Measuring settings again: {why}')
                show(tuner.Tuner(args.state, Ollama(args.ollama_url, 600), note).tune(args.chat_model)['chosen'])
        except (OllamaError, ValueError) as error:
            note(f'Not tuned: {error}')
        time.sleep(max(30, args.watch))


def say(service, args):
    speakers = crew(args)
    speakers.need()
    lounge = Lounge(service, None, None, speakers)
    asked = lounge.ask(args.text, [name.strip() for name in args.to.split(',') if name.strip()], args.thread)
    for turn in range(1, args.turns + 1):
        for speaker in lounge.order(asked['speakers']):
            answer = lounge.answer(asked['message_id'], speaker, turn)
            by = f' ({answer["model"]})' if len({speakers.model_of(name) for name in asked['speakers']}) > 1 else ''
            print(f'{lounge.titles[speaker]}{by}: {answer["text"]}' + (f'\n[{answer["checked"]}]' if answer.get('checked') else '') + '\n', flush=True)
    if asked['outside']:
        print(f'Left for {", ".join(asked["outside"])}. They answer when they next read their messages.')
    print(f'To continue: --thread {args.thread or asked["message_id"]}')
    return True


def main(argv=None):
    args = build_parser().parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(errors='replace')
    try:
        if args.command == 'tune':
            show(tune(args))
            return 0
        if args.command == 'health':
            return 0 if check_up(args) else 1
        with MemoryService(args.state, args.namespace, {'write': 'developer', 'build': 'developer'}.get(args.command, USER)) as service:
            action = {'verify': check, 'write': write, 'build': make, 'say': say, 'task': task}.get(args.command)
            if action:
                return 0 if action(service, args) else 1
            if args.command in workshop_cli.COMMANDS:
                shown, well = workshop_cli.perform(service, args, lambda: crew(args), note)
                show(shown)
                return 0 if well else 1
            if args.command == 'host':
                speakers = crew(args)
                speakers.need()
                lounge = Lounge(service, None, None, speakers)
                print('Answering messages for ' + ', '.join(lounge.titles) + '. Press Ctrl+C to stop.', flush=True)
                lounge.host(say=lambda text: print(text, flush=True), before=speakers.look)
                return 0
            show({'languages': lambda: languages(service, args), 'lounge': lambda: service.lounge(args.limit, everything=True),
                  'swarm': lambda: service.save_swarm(args.name.removeprefix('#'), args.members), 'lesson': lambda: service.lesson_share(args.title, args.text, args.language),
                  'team': lambda: team(service, args), 'trial': lambda: attempt(service, args)}[args.command]())
        return 0
    except KeyboardInterrupt:
        return 0
    except (ValueError, KeyError, OSError, sqlite3.Error, OllamaError) as error:
        print(json.dumps({'error': str(error), 'type': type(error).__name__}), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
