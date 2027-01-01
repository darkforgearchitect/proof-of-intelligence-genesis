"""One report on one piece of code: does it compile, do its names exist, is it risky, does it do what was asked?"""
from __future__ import annotations
from . import intent as intents
from .security_scan import scan

VERDICTS = {'failed': 'It does not compile or fails a test.', 'review': 'It compiles, but a person must look at the security leads.',
            'unchecked': 'Nothing here could compile it.', 'passed': 'Every check that ran passed. This does not prove that it is correct or safe.'}


def verify(languages, wanted, code, intent=None, run_tests=False, scanners=True, own=()):
    """Return {'language','verdict','meaning','compile','security','tests','not_checked'}."""
    language = languages.get(wanted)
    compiled = languages.check(language['name'], code, **({'own': own} if own else {}))
    security = scan(language, code, scanners and compiled['state'] != 'failed')
    missing = [f'{compiled["tool"]} proves only: {compiled["proves"]}' if 'proves' in compiled and compiled['state'] == 'passed' else compiled.get('why', '')]
    if own:
        missing.append(f'use of its own files: {", ".join(sorted(own))}')
    tests = None
    if intent and intent['tests']:
        if compiled['state'] == 'failed':
            tests = {'state': 'not run', 'why': 'it does not compile'}
        elif run_tests:
            tests = intents.test(language, code, intent)
        else:
            tests = {'state': 'not run', 'why': 'running generated code needs --run-tests'}
        if tests['state'] == 'not run':
            missing.append(f'tests not run: {tests["why"]}')
    else:
        missing.append('behaviour: no tests were given')
    if intent and intent['rules']:
        missing.append(f'{len(intent["rules"])} rules: only a person or a test can confirm them')
    missing += [name for name in security['scanners'] if 'failed' in name or 'no other rules' in name]
    risky = any(item['level'] != 'low' for item in security['findings'])
    verdict = 'failed' if compiled['state'] == 'failed' or tests and tests['state'] == 'failed' else 'review' if risky else 'unchecked' if compiled['state'] == 'not checked' else 'passed'
    return {'language': language['name'], 'verdict': verdict, 'meaning': VERDICTS[verdict], 'compile': compiled, 'security': security,
            **({'tests': tests} if tests else {}), 'not_checked': [item for item in missing if item]}


def problems(report):
    """What a writer has to fix, as text."""
    if report['compile']['state'] == 'failed':
        return f'{report["compile"]["tool"]} rejected it:\n{report["compile"]["output"][:1800]}'
    if report.get('tests', {}).get('state') == 'failed':
        return 'These tests failed:\n' + '\n'.join(f'- inputs {item["inputs"]}: expected {item["expected"]!r}, but it {item["got"]}' for item in report['tests']['failures'])
    risky = [item for item in report['security']['findings'] if item['level'] != 'low']
    return 'It compiles, but these security leads need a fix:\n' + '\n'.join(f'- line {item["line"]}: {item["rule"]}. {item["fix"]}' for item in risky[:8]) if risky else ''
