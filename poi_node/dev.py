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
from . import hardware, intent as intents, tasks, tuner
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
    parser.add_argument('--chat-model', help='Ollama model that writes and talks, e.g. gemma4:e2b (default: the tuned one)')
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
    check = checks(commands.add_parser('verify', help='compile a file, find names that do not exist, scan it, and test it against an intent'))
    check.add_argument('file', nargs='+', help='several files are checked at the same time')
    check.add_argument('--language', help='needed when the extension does not tell')
    check.add_argument('--intent', metavar='FILE')
    write = checks(commands.add_parser('write', help='let the model write a program and repair it until the tools accept it'))
    write.add_argument('task')
    write.add_argument('--language')
    write.add_argument('--out', metavar='FILE', help='save the code to a new file')
    make = checks(commands.add_parser('build', help='write one intent in one or more languages'))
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
    task = commands.add_parser('task', help='do a task on this computer; you approve every command before it runs')
    task.add_argument('task')
    task.add_argument('--folder', default='.', help='where commands start (default: here)')
    tune = commands.add_parser('tune', help='measure models and settings on this computer and keep the best')
    tune.add_argument('--show', action='store_true', help='show the current settings, measurements and changes')
    tune.add_argument('--reset', action='store_true', help='forget them and use automatic settings')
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


def model(args):
    """A client with the tuned settings, adjusted to the memory that is free now. Fills in args.chat_model."""
    client, args.chat_model = tuner.tuned(args.state, args.chat_model, args.context, args.ollama_url)
    if not args.chat_model:
        raise ValueError('name a model before the command, e.g. --chat-model gemma4:e2b, or run "tune" once to choose one')
    args.steward = tuner.Steward(args.state, client, args.chat_model, fixed=args.context is not None, say=note)
    if warning := args.steward.look():
        note(warning)
    return client


def note(text):
    print(text, file=sys.stderr, flush=True)


def write(service, args):
    ollama = model(args)
    if args.out and Path(args.out).exists():
        raise ValueError(f'{args.out} already exists')
    wanted = args.language or (service.languages.find(Path(args.out).suffix) or {}).get('name') if args.out else args.language
    wanted = wanted or (service.languages.mentioned(args.task) or {}).get('name')
    done = develop(service, service.languages, ollama, args.chat_model, args.task, wanted, scanners=not args.no_scanners)
    show(result(done, save(Path(args.out), done['code']) if args.out and done['code'] else None))
    return done['report'] is None or done['report']['verdict'] != 'failed'


def make(service, args):
    ollama, wanted = model(args), intents.load(args.intent)
    verdicts = []
    for done in build(service, service.languages, ollama, args.chat_model, wanted, args.language, run_tests=args.run_tests, scanners=not args.no_scanners):
        language = service.languages.get(done['language']) if done['language'] else None
        name = ''.join(letter if letter.isalnum() else '_' for letter in wanted['name'].lower())
        show(result(done, save(Path(args.out)/f'{name}_{language["name"]}{language["extension"]}', done['code']) if args.out and language else None))
        verdicts.append(done['report']['verdict'] if done['report'] else 'failed')
    return 'failed' not in verdicts


def check(service, args):
    intent = intents.load(args.intent) if args.intent else None

    def one(name):
        path = Path(name)
        with Languages(args.state) as store:  # SQLite connections belong to one thread
            return verify(store, args.language or path.suffix, path.read_text('utf-8-sig'), intent, args.run_tests, not args.no_scanners)
    with ThreadPoolExecutor(min(len(args.file), hardware.workers())) as pool:
        reports = dict(zip(args.file, pool.map(one, args.file)))
    show(reports if len(reports) > 1 else reports[args.file[0]])
    return all(report['verdict'] != 'failed' for report in reports.values())


def task(service, args):
    ollama = model(args)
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
    done = tasks.perform(service, ollama, args.chat_model, args.task, args.folder, approve, lambda text: print(text, flush=True))
    print(f'\n{done["state"].capitalize()}: {tasks.visible(done["result"])}\n{len(done["ran"])} commands ran, {done["refused"]} refused.' + (' The model can misread output, so check its answer against what is shown above.' if done['ran'] else ''))
    return done['state'] == 'done'


def tune(args):
    if args.reset:
        tuner.write(args.state, {**tuner.read(args.state), 'chosen': None, 'measured': []})
        tuner.record(args.state, 'back to automatic settings', 'you asked for it')
    if args.show or args.reset:
        return tuner.read(args.state)
    print('Measuring. This takes some minutes and keeps the processor busy; close heavy programs first.', file=sys.stderr, flush=True)
    return tuner.Tuner(args.state, Ollama(args.ollama_url, 600), note).tune(args.chat_model)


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
    lounge = Lounge(service, model(args), args.chat_model)
    asked = lounge.ask(args.text, [name.strip() for name in args.to.split(',') if name.strip()], args.thread)
    for turn in range(1, args.turns + 1):
        for speaker in asked['speakers']:
            answer = lounge.answer(asked['message_id'], speaker, turn)
            print(f'{lounge.titles[speaker]}: {answer["text"]}' + (f'\n[{answer["checked"]}]' if answer.get('checked') else '') + '\n', flush=True)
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
            if args.command == 'host':
                lounge = Lounge(service, model(args), args.chat_model)
                print('Answering messages for ' + ', '.join(lounge.titles) + '. Press Ctrl+C to stop.', flush=True)
                lounge.host(say=lambda text: print(text, flush=True), before=args.steward.look)
                return 0
            show({'languages': lambda: languages(service, args), 'lounge': lambda: service.lounge(args.limit, everything=True),
                  'swarm': lambda: service.save_swarm(args.name.removeprefix('#'), args.members), 'lesson': lambda: service.lesson_share(args.title, args.text, args.language)}[args.command]())
        return 0
    except KeyboardInterrupt:
        return 0
    except (ValueError, KeyError, OSError, sqlite3.Error, OllamaError) as error:
        print(json.dumps({'error': str(error), 'type': type(error).__name__}), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
