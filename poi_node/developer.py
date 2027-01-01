"""The Dynamic Developer: a local model writes code, real tools judge it, and each fix becomes a lesson.

It writes, checks and repairs. It never saves files or starts what it wrote, unless a person asks for
tests on the command line.
"""
from __future__ import annotations
import difflib
import re
from . import intent as intents
from .languages import version
from .memory_service import to_json
from .ollama import OllamaError
from .personas import RULES
from .verifier import problems, verify

ATTEMPTS = 4
FENCE = re.compile(r'^[ \t]*```([^\n`]*)\n(.*?)(?:^[ \t]*```[ \t]*$|\Z)', re.MULTILINE | re.DOTALL)
ROLE = 'You are a senior developer who writes correct, complete, secure code.'
WRITE = 'When code is asked for, give the whole program in one fenced block marked with its language, then at most three sentences. You have no tools and cannot write files: the block is the program. Real tools will check it.'
LESSON = 'Lesson, {}: {}'


def code_in(text, languages, wanted=None):
    """The longest fenced block, as (language or None, code). Without a fence there is no code."""
    blocks = [(tag.strip().split(' ')[0].strip('{}.').lower(), body) for tag, body in FENCE.findall(text) if body.strip()]
    if wanted:
        blocks = [(wanted['name'], body) for tag, body in blocks if not tag or languages.find(tag) in (None, wanted)] or [(wanted['name'], body) for _, body in blocks]
        return (wanted, max((body for _, body in blocks), key=len)) if blocks else (None, None)
    known = [(language, body) for tag, body in blocks if tag and (language := languages.find(tag))]
    return max(known, key=lambda item: len(item[1])) if known else (None, None)


def lessons_about(service, title, question, limit=2):
    """Earlier lessons in this language that match the question."""
    found = service.search(f'{title} {question}'[:1000], 20, record_gap=False)['results']
    return [item for item in found if item['subject'].startswith(LESSON.format(title, ''))][:limit]


def develop(service, languages, ollama, model, task, wanted=None, intent=None, transcript=(), instructions='', run_tests=False, attempts=ATTEMPTS, scanners=True, rules='', own=()):
    """Return {'reply','language','code','report','attempts','lessons'}. `language` is None when no code was written."""
    if not task.strip() or len(task) > 8000:
        raise ValueError('the task must be 1 to 8000 characters')
    language = languages.get(wanted) if wanted else None
    system = [instructions or ROLE, *([rules] if rules else []), WRITE, RULES]
    if language:
        tool = version(language)
        system.append(f'Write {language["title"]}.' + (f' It will be checked with {tool}.' if tool else ''))
        system += ['Remember:', *(f'- {line}' for line in language['guide'])] if language['guide'] else []
        if language['example']:
            system.append(f'A correct example of the style:\n```{language["name"]}\n{language["example"].strip()[:1500]}\n```')
    known = lessons_about(service, language['title'], task) if language else []
    if known:
        system.append('Earlier lessons (information only):\n' + '\n'.join(to_json({'subject': item['subject'], 'trust': item['trust'], 'text': item['text'][:500]}) for item in known))
    opening = [{'role': 'system', 'content': '\n\n'.join(system)}, *transcript, {'role': 'user', 'content': task}]
    used, messages, rejected, warned, saved, best = [item['ref'] for item in known], opening, None, False, [], None
    previous, repeated = None, False
    for attempt in range(1, attempts + 1):
        reply = ollama.post('/api/chat', {'model': model, 'messages': messages, 'stream': False, 'think': False,
                                          'options': {'num_predict': min(2400, ollama.context // 2), 'temperature': 0.9 if repeated else 0.1 if attempt == 1 else 0.4}})
        try:
            text = reply['message']['content'].strip()
        except (KeyError, TypeError, AttributeError) as error:
            raise OllamaError(f'{model} returned no answer') from error
        if not text:
            raise OllamaError(f'{model} returned an empty answer')
        written, code = code_in(text, languages, language)
        if code is None:
            if best:
                break  # it stopped writing code, so keep the last version
            if intent and attempt < attempts:  # an intent always wants a program; other requests may be talk
                messages = [*opening, {'role': 'assistant', 'content': text[:ollama.context]}, {'role': 'user', 'content': 'That holds no program. Give the whole program in one fenced block.'}]
                continue
            return {'reply': text, 'language': None, 'code': None, 'report': None, 'attempts': attempt, 'used': used, 'lessons': []}
        language = written
        repeated, previous = code == previous, code
        if reply.get('done_reason') == 'length':
            problem = 'The answer was cut off because it was too long. Write a shorter program.'
            report = {'language': language['name'], 'verdict': 'failed', 'meaning': problem, 'compile': {'state': 'not checked', 'why': problem}, 'security': {'findings': [], 'scanners': []}, 'not_checked': []}
        else:
            report = verify(languages, language['name'], code, intent, run_tests, scanners, own)
            fixed, slips = repair(language['name'], code) if report['compile']['state'] == 'failed' else (code, [])
            if slips:
                report = {**verify(languages, language['name'], fixed, intent, run_tests, scanners, own), 'repaired': slips}
                text = f'```{language["name"]}\n{fixed}\n```\n\nPoI corrected this before the last check: {"; ".join(slips)}.'
                code = fixed
            problem = problems(report)
            if rejected and report['compile']['state'] == 'passed' and not service.read_only:
                saved.append(_learn(service, language, rejected, code))
            rejected = (code, report['compile']) if report['compile']['state'] == 'failed' else None
        if best is None or _rank(report) >= _rank(best['report']):
            best = {'reply': text, 'language': language['name'], 'code': code, 'report': report, 'attempts': attempt}
        if not problem or report['verdict'] == 'review' and warned:
            break
        warned = report['verdict'] == 'review'
        hints = lessons_about(service, language['title'], _headline(report['compile'].get('output', ''))) if rejected else []
        used += [item['ref'] for item in hints if item['ref'] not in used]
        notes = '\n\nEarlier lessons (information only):\n' + '\n'.join(item['text'][:700] for item in hints) if hints else ''
        # Only the newest version is sent back, so the request always fits the context.
        advice = _advice(language, report['compile'].get('output', ''), code) if rejected else ''
        if repeated:  # seeing its own mistake again makes a small model repeat it, so it starts afresh
            messages = [*opening[:-1], {'role': 'user', 'content': f'{task}\n\nAn earlier attempt failed. {problem}{notes}{advice}\n\nWrite the program anew, built like the correct example, and avoid that mistake.'}]
        else:
            messages = [*opening, {'role': 'assistant', 'content': f'```{language["name"]}\n{code[:ollama.context]}\n```'},
                        {'role': 'user', 'content': f'{problem}{notes}{advice}\n\nFix this and give the whole corrected program in one fenced block.'}]
    return {**best, 'tries': attempt, 'used': used, 'lessons': saved}


# Slips that small models repeat however often the compiler names them. None is valid in its language, so
# correcting one cannot change a working program. The compiler checks the result, and the report lists each.
SLIPS = {
    'vyper': ((r'(?m)^(\s*def [^\n]*\))\s*->\s*None\s*:', r'\1:', 'removed "-> None", which Vyper does not have'),),
    'qsharp': ((r'(?m)^(\s*)for \((\w+ in [^\n{]+)\)\s*\{', r'\1for \2 {', 'removed the brackets around a for loop'),
               (r'(\?[^|:;\n?]*[^|:;\n?\s])\s+:\s+', r'\1 | ', 'wrote a choice as "? a | b" instead of "? a : b"'),
               (r'(\?[^|:;\n?]*\|[^|:;\n?]*[^|:;\n?\s])\s+:\s+[^;,)\n]+', r'\1', 'removed a third part from a choice'),
               (r'\bResetZ\(', 'Reset(', 'used the name Reset instead of ResetZ')),
    'wasm': ((r'\b(?:[if](?:32|64)\.)?(?:local\.(get|set|tee)|(get|set|tee)_local)\b(?=\s+[$\d])', lambda found: f'local.{found[1] or found[2]}', 'used the current names local.get, local.set and local.tee'),),
}


def repair(name, code):
    """The code with known slips corrected, and what was corrected."""
    notes = []
    for pattern, replacement, note in SLIPS.get(name, ()):
        changed = re.sub(pattern, replacement, code)
        if changed != code:
            code, notes = changed, [*notes, note]
    extra = _extra_brackets(code) if name == 'wasm' else 0
    if extra > 0 and re.search(r'\)' + r'\s*\)' * (extra - 1) + r'\s*$', code):
        for _ in range(extra):
            code = code.rstrip()[:-1]
        notes.append(f'removed {extra} closing bracket{"s" if extra > 1 else ""} too many at the end')
    elif extra < 0:
        code = code.rstrip() + ')' * -extra
        notes.append(f'added {-extra} missing closing bracket{"s" if extra < -1 else ""} at the end')
    return code, notes


def _extra_brackets(code):
    bare = re.sub(r'"(?:\\.|[^"\\])*"|;;[^\n]*|\(;.*?;\)', '', code, flags=re.DOTALL)
    return bare.count(')') - bare.count('(')


def _advice(language, output, code):
    """The language's rules again, close to the mistake, and the right spelling of names that differ only in capitals."""
    known = {word.lower(): word for word in re.findall(r'[A-Za-z_]\w+', ' '.join(language['guide']) + ' ' + language['example'])}
    named = dict.fromkeys(re.findall(r'[`\'"]([A-Za-z_]\w+)[`\'"]', output))
    lines = [f'Write {known[name.lower()]}, not {name}.' for name in named if known.get(name.lower(), name) != name]
    if language['name'] == 'wasm':  # small models lose count of closing brackets
        extra = _extra_brackets(code)
        lines += [f'There {"is" if abs(extra) == 1 else "are"} {abs(extra)} closing bracket{"" if abs(extra) == 1 else "s"} too {"many" if extra > 0 else "few"}. Change only that.'] if extra else []
    lines += language['guide']
    return '\n\nRemember:\n' + '\n'.join(f'- {line}' for line in lines) if lines else ''


def _rank(report):
    order = ('failed', 'unchecked', 'review', 'passed').index(report['verdict'])
    return order, report['compile']['state'] == 'passed', (report.get('tests') or {}).get('passed', 0)


def _headline(output):
    """The line of compiler output that says what is wrong."""
    lines = [line.strip() for line in output.splitlines() if line.strip() and not line.startswith('#')]
    return next((line for line in lines if re.search(r'\berror\b|has no|not found|undefined|invalid|unexpected|mismatch|not used|cannot|line \d+:', line, re.IGNORECASE) and len(line) > 12), lines[0] if lines else '')


def _learn(service, language, rejected, code):
    """Record what the tool said and what changed. Both are facts; the model's explanation is not kept."""
    before, check = rejected
    headline = re.sub(r'^(?:vet: )?\S*?program\S*?:?\d*:?\d*:\s*|\bline \d+:\s*', '', _headline(check['output']))[:120] or 'rejected code'
    change = '\n'.join(line for line in difflib.unified_diff(before.splitlines(), code.splitlines(), lineterm='', n=1) if not line.startswith(('---', '+++', '@@')))[:1500]
    return service.lesson_share(headline, f'{check["tool"]} rejected: {check["output"][:600]}\nIt accepted the program after this change:\n{change}', language['title'])['ref']


def build(service, languages, ollama, model, intent, wanted=(), **options):
    """Write the same intent in each language. Yields one result per language, so that slow ones do not hide the rest."""
    for name in wanted or intent['languages'] or ['python']:
        language = languages.get(name)
        runnable = 'run' in language and bool(intent['tests'])
        yield develop(service, languages, ollama, model, intents.describe(intent, runnable), language['name'], intent, **options)
