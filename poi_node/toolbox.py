"""Tools with fixed commands, and tech stacks made from them.

An agent chooses tools by name and never writes a command line. A new command comes only from a stack
that a person accepted, because it names a program to run.
"""
from __future__ import annotations
import json
import re
from pathlib import Path

DATA = Path(__file__).resolve().parent/'workshop_data'
FIELDS = {'languages', 'tools', 'agents', 'workflow', 'starter', 'commands', 'packages', 'parts'}
COMMAND = re.compile(r'[a-z][a-z0-9-]{0,30}')
PACKAGE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,80}(?:\[[A-Za-z0-9,._-]+\])?(?:(?:==|>=|<=|~=|<|>)[0-9][0-9A-Za-z.*]*)?')
MOST = 30


def _read(name):
    return json.loads((DATA/name).read_text('utf-8'))


TOOLS = _read('tools.json')
STACKS = _read('stacks.json')


def blueprint(given):
    """A checked stack. Names of languages, agents and workflows are checked when a workstation is made."""
    if not isinstance(given, dict) or (unknown := sorted(set(given) - FIELDS)):
        raise ValueError(f'a stack has no field {unknown[0]!r}. Fields: {", ".join(sorted(FIELDS))}' if isinstance(given, dict) else 'a stack is an object with languages, tools and agents')
    stack = {}
    for field in ('languages', 'tools', 'agents', 'packages'):
        names = given.get(field) or []
        if not isinstance(names, list) or len(names) > MOST or not all(isinstance(name, str) and name.strip() for name in names):
            raise ValueError(f'{field} is a list of at most {MOST} names')
        stack[field] = list(dict.fromkeys(names))
    for field in ('workflow', 'starter'):
        if given.get(field) is not None and not isinstance(given[field], str):
            raise ValueError(f'{field} is one name')
        stack[field] = given.get(field) or None
    for name in stack['tools']:
        if name not in TOOLS:
            raise ValueError(f'no tool {name!r}. Tools: {", ".join(TOOLS)}. For another program, publish a stack with its commands, which a person then accepts')
    for name in stack['packages']:
        if not PACKAGE.fullmatch(name):  # pip also takes options, addresses and folders, which could run anything
            raise ValueError(f'{name!r} is not a package name such as requests or requests==2.32.5')
    parts = given.get('parts') or {}
    if not isinstance(parts, dict) or not all(isinstance(text, str) for pair in parts.items() for text in pair):
        raise ValueError('parts chooses languages for the workflow, such as {"api": "go"}')
    commands = given.get('commands') or {}
    if not isinstance(commands, dict) or len(commands) > MOST or not all(COMMAND.fullmatch(name) and isinstance(line, list) and 0 < len(line) <= 30 and all(isinstance(part, str) and part and '\0' not in part for part in line) for name, line in commands.items()):
        raise ValueError('commands is an object such as {"test": ["npm", "test"]}: a name, and the program with its arguments as a list')
    return {**stack, 'parts': parts, 'commands': commands}
