"""PoI Intent: a small language that says what a program must do, for a model to write in any language.

An intent file is TOML with a goal, typed inputs and output, rules and tests. The same tests judge
every implementation, whichever language it is in. See AI_CODING.md.
"""
from __future__ import annotations
import math
import tempfile
import tomllib
from contextlib import contextmanager
from pathlib import Path
from .languages import PLACES, fill, run, start

SCALARS = {'integer': int, 'number': (int, float), 'boolean': bool, 'text': str}
FIELDS = {'name', 'goal', 'languages', 'rules', 'inputs', 'output', 'tests'}
ARGUMENTS = 30_000  # characters; Windows allows 32,767 for a whole command
CONTRACT = 'Write a complete program. It is called with {arguments}It reads nothing else, and prints only the result to standard output{output}.'


class IntentError(ValueError):
    """The intent file is not usable."""


def load(path):
    try:
        return parse(Path(path).read_text('utf-8-sig'))
    except UnicodeDecodeError as error:
        raise IntentError(f'{path} is not UTF-8 text') from error


def parse(text):
    """Return a checked intent. Every type and test is verified before a model sees it."""
    try:
        intent = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise IntentError(f'not valid TOML: {error}') from error
    if unknown := sorted(set(intent) - FIELDS):
        raise IntentError(f'unknown field: {", ".join(unknown)}. Fields: {", ".join(sorted(FIELDS))}')
    for field, limit in (('name', 60), ('goal', 2000)):
        if not isinstance(intent.get(field), str) or not 0 < len(intent[field].strip()) <= limit:
            raise IntentError(f'{field} must be text of 1 to {limit} characters')
    for field in ('languages', 'rules'):
        if not isinstance(intent.setdefault(field, []), list) or not all(isinstance(item, str) and item.strip() for item in intent[field]):
            raise IntentError(f'{field} must be a list of texts')
    inputs, tests = intent.setdefault('inputs', {}), intent.setdefault('tests', [])
    if not isinstance(inputs, dict) or not isinstance(tests, list) or not all(isinstance(test, dict) for test in tests):
        raise IntentError('inputs must be a table, and tests must be [[tests]] tables')
    for name, kind in inputs.items():
        _kind(kind, f'input {name}')
    if tests and 'output' not in intent:
        raise IntentError('tests need an output type')
    if 'output' in intent:
        _kind(intent['output'], 'output')
    for number, test in enumerate(tests, 1):
        if set(test) != {'inputs', 'output'} or not isinstance(test['inputs'], dict) or set(test['inputs']) != set(inputs):
            raise IntentError(f'test {number} needs an output and exactly these inputs: {", ".join(inputs) or "none"}')
        for name, kind in inputs.items():
            _fits(test['inputs'][name], kind, f'test {number}, input {name}')
        _fits(test['output'], intent['output'], f'test {number}, output')
    return intent


def _kind(kind, where):
    if not isinstance(kind, str) or kind.removeprefix('list of ') not in SCALARS:
        raise IntentError(f'{where} must be integer, number, boolean, text, or "list of" one of these')


def _fits(value, kind, where):
    if kind.startswith('list of '):
        if not isinstance(value, list):
            raise IntentError(f'{where} must be a list')
        for item in value:
            _fits(item, kind[8:], where)
            if isinstance(item, str) and (not item or '\n' in item):
                raise IntentError(f'{where}: a text in a list must have characters and no line break')
        return
    if not isinstance(value, SCALARS[kind]) or isinstance(value, bool) and kind != 'boolean' or isinstance(value, float) and not math.isfinite(value):
        raise IntentError(f'{where} must be {kind}')
    if isinstance(value, str) and ('\0' in value or '\r' in value):
        raise IntentError(f'{where} holds a character that cannot be passed to a program')


def describe(intent, runnable):
    """The intent as a request to a model. `runnable` adds how the program will be called."""
    lines = [f'Program: {intent["name"]}', f'Goal: {intent["goal"].strip()}']
    if intent['inputs']:
        lines.append('Inputs: ' + ', '.join(f'{name} ({kind})' for name, kind in intent['inputs'].items()))
    if 'output' in intent:
        lines.append(f'Output: {intent["output"]}')
        if runnable:
            lines.append(_contract(intent))
    lines += ['Rules:', *(f'- {rule}' for rule in intent['rules'])] if intent['rules'] else []
    if intent['tests']:
        lines += ['Examples it must satisfy:', *(f'- {", ".join(f"{name} = {value!r}" for name, value in test["inputs"].items())} gives {test["output"]!r}' for test in intent['tests'][:8])]
    return '\n'.join(lines)


def _contract(intent):
    """How the program is called. Models take a list for several arguments unless an example shows that it is one."""
    told = []
    for name, kind in intent['inputs'].items():
        if kind.startswith('list'):
            example = next((encode(test['inputs'][name]) for test in intent['tests'] if len(test['inputs'][name]) > 1), None)
            told.append(f'{name}: the whole list in this one argument, its items separated by line breaks' + (f' (for example the single argument {example!r})' if example else '') + ', or an empty argument when the list is empty')
        else:
            told.append(name + (': true or false' if kind == 'boolean' else ''))
    count = len(told)
    arguments = f'exactly {count} command-line argument{"" if count == 1 else "s"}:\n' + '\n'.join(f'{number}. {text}' for number, text in enumerate(told, 1)) + '\n' if told else 'no arguments. '
    output = ', one item per line' if intent['output'].startswith('list') else ', as true or false' if intent['output'] == 'boolean' else ''
    return CONTRACT.format(arguments=arguments, output=output)


def encode(value):
    if isinstance(value, bool):
        return 'true' if value else 'false'
    return '\n'.join(encode(item) for item in value) if isinstance(value, list) else str(value)


def matches(printed, expected):
    """Compare what a program printed with the expected value, by type."""
    if isinstance(expected, list):
        lines = printed.strip('\n').split('\n') if printed.strip('\n') else []
        return len(lines) == len(expected) and all(map(matches, lines, expected))
    if isinstance(expected, str):
        return printed.removesuffix('\n') == expected
    if isinstance(expected, bool):
        return printed.strip().lower() == encode(expected)
    try:
        return math.isclose(float(printed), expected, rel_tol=1e-9, abs_tol=1e-12) if isinstance(expected, float) else float(printed) == expected if '.' in printed else int(printed) == expected
    except ValueError:
        return False


@contextmanager
def started(language, code):
    """Build a program in a folder of its own. Gives (command, folder, None), or (None, None, why it cannot start)."""
    steps = language.get('run')
    if steps is None:
        yield None, None, f'PoI cannot start {language["title"]} programs'
        return
    with tempfile.TemporaryDirectory(prefix='poi-test-', ignore_cleanup_errors=True) as folder:
        work = Path(folder).resolve()
        file = 'program' + language['extension']
        (work/file).write_text(code, 'utf-8', newline='\n')
        values = {**PLACES, '{file}': file, '{program}': str(work/'program.exe')}
        if 'build' in steps:
            exit_code, output = run([fill(part, values) for part in steps['build']], work, 120)
            if exit_code != 0:
                yield None, None, f'the program could not be built: {output[:1000] or "out of time"}'
                return
        yield [fill(part, values) for part in steps['start']], work, None


def test(language, code, intent, seconds=10):
    """Build the program and run every test. This starts the program: it has all the rights of the user who runs PoI."""
    with started(language, code) as (command, work, why):
        if command is None:
            return {'state': 'not run', 'why': why}
        failures = []
        for number, case in enumerate(intent['tests'], 1):
            exit_code, printed, errors = start(command + [encode(case['inputs'][name]) for name in intent['inputs']], work, seconds)
            if exit_code == 127 and 'is not installed' in printed:
                return {'state': 'not run', 'why': printed}
            if exit_code == 0 and matches(printed, case['output']):
                continue
            what = f'did not finish within {seconds} s' if exit_code is None else f'printed {printed[:200]!r}' if exit_code == 0 else f'stopped with code {exit_code}: {errors.strip()[-400:]}'
            failures.append({'test': number, 'inputs': case['inputs'], 'expected': case['output'], 'got': what})
    return {'state': 'failed' if failures else 'passed', 'passed': len(intent['tests']) - len(failures), 'total': len(intent['tests']), **({'failures': failures[:5]} if failures else {})}


def call(language, code, intent, inputs, seconds=30):
    """Start the program once on checked inputs and return its output as the intent's type. Same rights as test()."""
    if not isinstance(inputs, dict) or set(inputs) != set(intent['inputs']):
        raise IntentError(f'give exactly these inputs: {", ".join(f"{name} ({kind})" for name, kind in intent["inputs"].items()) or "none"}')
    for name, kind in intent['inputs'].items():
        _fits(inputs[name], kind, name)
    with started(language, code) as (command, work, why):
        if command is None:
            raise IntentError(why)
        arguments = [encode(inputs[name]) for name in intent['inputs']]
        if sum(map(len, arguments)) > ARGUMENTS:
            raise IntentError(f'the inputs are longer than {ARGUMENTS} characters, which is what Windows can pass to a program')
        exit_code, printed, errors = start(command + arguments, work, seconds)
    if exit_code != 0:
        raise IntentError(f'it did not finish within {seconds} s' if exit_code is None else printed if exit_code == 127 else f'it stopped with code {exit_code}: {errors.strip()[-400:]}')
    return decode(printed, intent['output'])


def decode(printed, kind):
    """What a program printed, as the type it promised."""
    if kind.startswith('list of '):
        return [decode(line, kind[8:]) for line in printed.strip('\n').split('\n')] if printed.strip('\n') else []
    text = printed.removesuffix('\n')
    try:
        return text if kind == 'text' else {'true': True, 'false': False}[text.strip().lower()] if kind == 'boolean' else int(text) if kind == 'integer' else float(text)
    except (KeyError, ValueError):
        raise IntentError(f'it printed {text[:200]!r}, which is not {kind}') from None
