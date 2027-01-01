"""Look for common security mistakes in one source file: built-in rules, plus Slither and Bandit where installed.

Every finding is a lead for a person to check. Finding nothing does not show that code is safe.
"""
from __future__ import annotations
import ast
import json
import re
import shutil
import tempfile
from pathlib import Path
from .languages import run

LEVELS = ('high', 'medium', 'low')
SECRET = re.compile(r'''(?ix)\bAKIA[0-9A-Z]{16}\b | -----BEGIN\ [A-Z ]*PRIVATE\ KEY----- | \bgh[pousr]_[A-Za-z0-9]{30,}
    | \b(?:password|passwd|secret|api_?key|access_?token|private_?key)\b['"]?\s*(?:(?::\s*[A-Za-z&' ]+)?=|:|:=)\s*['"][^'"\s{}$<]{8,}['"]''')
SQL = r'(?:SELECT\s.+\sFROM|INSERT\s+INTO|UPDATE\s.+\sSET|DELETE\s+FROM)\b'

# language: [(rule, level, pattern, what to do)], matched against code without comments
RULES = {
    'rust': [('unsafe code', 'medium', r'\bunsafe\s*(?:\{|fn|impl)', 'Remove it, or write down why every pointer and length in it is valid.'),
             ('shell command', 'high', r'Command::new\(\s*"(?:sh|bash|cmd|powershell)(?:\.exe)?"', 'Start the program directly and pass each argument with .arg().'),
             ('SQL built from text', 'high', rf'format!\(\s*"{SQL}[^"]*\{{', 'Use bound parameters.')],
    'go': [('certificate check off', 'high', r'InsecureSkipVerify:\s*true', 'Remove it, and trust the right certificate instead.'),
           ('shell command', 'high', r'exec\.Command(?:Context)?\([^)"]*"(?:sh|bash|cmd|powershell)(?:\.exe)?"', 'Start the program directly and pass each argument separately.'),
           ('SQL built from text', 'high', rf'Sprintf\(\s*["`]{SQL}[^"`]*%', 'Use placeholders such as $1.'),
           ('unsafe package', 'medium', r'"unsafe"', 'Avoid it, or write down why every pointer is valid.')],
    'postgresql': [('query built from text', 'high', r'\bEXECUTE\s+(?!format\(|FUNCTION\b|PROCEDURE\b|ON\b)[^;]*\|\|', "Use EXECUTE ... USING for values and format('%I') for names."),
                   ('changes every row', 'medium', r'\b(?:DELETE\s+FROM\s+[\w."]+|UPDATE\s+[\w."]+\s+SET\s+(?:(?!\bWHERE\b)[^;])+)\s*;', 'Add WHERE, unless every row is meant.'),
                   ('all rights granted', 'medium', r'\bGRANT\s+ALL\b|\bTO\s+PUBLIC\b', 'Grant only the rights that are needed.'),
                   ('SECURITY DEFINER without search_path', 'high', r'\bSECURITY\s+DEFINER\b(?!(?:(?!;).)*\bSET\s+search_path\b)', 'Add SET search_path = pg_catalog, pg_temp.')],
    'solidity': [('tx.origin', 'high', r'\btx\.origin\b', 'Use msg.sender: a contract the user calls could pass a tx.origin check.'),
                 ('delegatecall', 'high', r'\.delegatecall\b', 'It runs other code on your storage. Allow only a fixed, trusted address.'),
                 ('selfdestruct', 'medium', r'\bselfdestruct\s*\(', 'Avoid it: its behaviour has changed between network upgrades.'),
                 ('unchecked call result', 'high', r'(?<=[;{}])\s*[\w.\[\]()]+\.(?:call|send)\s*(?:\{[^}]*\})?\s*\([^;]*\)\s*;', 'Check the returned success value.'),
                 ('predictable randomness', 'medium', r'keccak256\([^;]*(?:block\.(?:timestamp|number|prevrandao|difficulty)|blockhash)', 'Block values can be predicted or influenced; use a verifiable random source.'),
                 ('unchecked arithmetic', 'low', r'\bunchecked\s*\{', 'Write down why no value can overflow.')],
    'vyper': [('tx.origin', 'high', r'\btx\.origin\b', 'Use msg.sender.'),
              ('raw_call', 'medium', r'\braw_call\s*\(', 'Check its result, and change state before it.'),
              ('delegate call', 'high', r'is_delegate_call\s*=\s*True', 'It runs other code on your storage. Allow only a fixed, trusted address.'),
              ('selfdestruct', 'medium', r'\bselfdestruct\s*\(', 'Avoid it: its behaviour has changed between network upgrades.')],
    'yul': [('unchecked call result', 'high', r'\bpop\s*\(\s*(?:call|delegatecall|staticcall)\s*\(', 'Revert when the call returns 0.'),
            ('delegatecall', 'high', r'\bdelegatecall\s*\(', 'It runs other code on your storage. Allow only a fixed, trusted address.'),
            ('selfdestruct', 'medium', r'\bselfdestruct\s*\(', 'Avoid it: its behaviour has changed between network upgrades.')],
    'huff': [('unchecked call result', 'high', r'\b(?:call|delegatecall|staticcall)\s+pop\b', 'Revert when the call returns 0.'),
             ('delegatecall', 'high', r'\bdelegatecall\b', 'It runs other code on your storage. Allow only a fixed, trusted address.'),
             ('tx.origin', 'high', r'(?<![\w.])origin\b', 'Use caller.')],
    'dart': [('certificate check off', 'high', r'badCertificateCallback\s*=\s*\([^)]*\)\s*(?:=>\s*true|\{\s*return\s+true)', 'Remove it, and trust the right certificate instead.'),
             ('shell command', 'high', r'runInShell:\s*true', 'Start the program directly and pass each argument separately.'),
             ('unencrypted address', 'low', r'''['"]http://(?!localhost|127\.0\.0\.1|10\.0\.2\.2)''', 'Use https.')],
}
RULES['flutter'] = RULES['dart']
RULES['ruby'] = [('eval of changing text', 'high', r'(?<![\w.])(?:eval|instance_eval|class_eval)[ (]+(?!["\'][^"\'#]*["\'])(?=\S)(?!do\b|\{)', 'Use a table of allowed methods, or JSON.parse for data.'),
                 ('shell command', 'high', r'(?<![\w.])(?:system|exec|spawn|IO\.popen|Open3\.\w+)[ (]+"[^"\n]*#\{|`[^`\n]*#\{|%x[({\[][^)}\]\n]*#\{', 'Pass the program and each argument separately: system("git", "log", name).'),
                 ('unsafe loading', 'high', r'\bMarshal\.(?:load|restore)\b|\bYAML\.unsafe_load', 'Loading can run code. Use JSON.parse or YAML.safe_load.'),
                 ('certificate check off', 'high', r'\bVERIFY_NONE\b', 'Remove it, and trust the right certificate instead.'),
                 ('SQL built from text', 'high', rf'"{SQL}[^"]*#\{{', 'Use bound parameters.'),
                 ('weak hash', 'low', r'\bDigest::(?:MD5|SHA1)\b', 'Use Digest::SHA256, or has_secure_password for passwords.')]
RULES['rails'] = [*RULES['ruby'],
                  ('query built from text', 'high', r'\.(?:where|order|find_by_sql|joins|having|group|pluck|select|exists\?|delete_by|destroy_by)[ (]+"[^"\n]*#\{', 'Use where(name: name) or where("name = ?", name).'),
                  ('unescaped HTML', 'high', r'\.html_safe\b|(?<![\w.])raw[ (]+(?=[\w@])', 'Remove it: Rails escapes text by itself. Use sanitize for HTML that users write.'),
                  ('any parameter accepted', 'high', r'\.permit!', 'Name each allowed parameter with params.expect.'),
                  ('class chosen by the user', 'high', r'params\b[^\n;]*\.(?:constantize|safe_constantize)\b|\b(?:public_)?send[ (]+params\b', 'Use a table of allowed classes or methods.'),
                  ('forged request check off', 'medium', r'\bskip_forgery_protection\b|skip_before_action\s+:verify_authenticity_token|protect_from_forgery\s+with:\s*:null_session', 'Keep it on, unless the request carries its own signature or token.'),
                  ('redirect chosen by the user', 'medium', r'\bredirect_to[ (]+params\b|allow_other_host:\s*true', 'Redirect only to addresses your app makes.')]
RULES['django'] = [('unescaped HTML', 'high', r'\bmark_safe\s*\(\s*(?!["\'][^"\'{%]*["\']\s*\))', 'Use format_html, which escapes each value.'),
                   ('query built from text', 'high', r'\.(?:raw|extra|RawSQL)\s*\([^)\n]*(?:\bf["\']|["\']\s*%\s|\.format\()|\bRawSQL\s*\(\s*f["\']', 'Use filter(), or pass values in params.'),
                   ('forged request check off', 'medium', r'@csrf_exempt\b', 'Keep it on, unless the request carries its own signature or token.'),
                   ('debug mode on', 'medium', r'\bDEBUG\s*=\s*True\b', 'Read it from the environment, and keep it off in production: error pages show settings.'),
                   ('any host accepted', 'medium', r'\bALLOWED_HOSTS\s*=\s*\[\s*["\']\*["\']', 'Name your own hosts.'),
                   ('secret in code', 'high', r'\bSECRET_KEY\s*=\s*["\'][^"\'\n]{8,}["\']', 'Read it from the environment, and replace it if it was ever shared.'),
                   ('every field accepted', 'medium', r'\bfields\s*=\s*["\']__all__["\']', 'Name the fields: new ones would be editable without anyone noticing.')]
RULES['javascript'] = [('text shown as HTML', 'high', r'''\.(?:inner|outer)HTML\s*\+?=(?!=)(?!\s*["'`][^"'`$]*["'`]\s*[;\n}])|\.insertAdjacentHTML\s*\(|\bdocument\.write(?:ln)?\s*\(''', 'Use textContent, or make elements with createElement.'),
                       ('eval of changing text', 'high', r'''(?<![\w.$])(?:eval|Function)\s*\(|\bset(?:Timeout|Interval)\s*\(\s*["'`]''', 'Use JSON.parse for data, and pass functions to timers.'),
                       ('shell command', 'high', r'''(?:\bchild_process\.|(?<![\w.)]))exec(?:Sync)?\s*\(\s*(?:`[^`]*\$\{|["'][^"'\n]*["']\s*\+)|\bshell:\s*true''', 'Use execFile and pass each argument separately.'),
                       ('SQL built from text', 'high', rf'[`"\']{SQL}[^`;]*(?:\$\{{|["\']\s*\+)', 'Use bound parameters.'),
                       ('certificate check off', 'high', r'\brejectUnauthorized:\s*false|NODE_TLS_REJECT_UNAUTHORIZED', 'Remove it, and trust the right certificate instead.'),
                       ('message to any site', 'medium', r'''\.postMessage\s*\([^;]*,\s*["']\*["']''', 'Name the origin that may read it.')]
RULES['html'] = [*RULES['javascript'],
                 ('script from another server', 'medium', r'''<script\b(?![^>]*\bintegrity=)[^>]*\bsrc\s*=\s*["']?(?:https?:)?//''', 'Keep a copy with your page, or add integrity and crossorigin.')]
PYTHON = {'python', 'cirq', 'qiskit', 'django'}
# A US Social Security number. Numbers that were never given out, such as 000-00-0000, stay usable as examples.
PERSONAL = re.compile(r'(?<![\w-])(?!000|666|9)\d{3}-(?!00)\d{2}-(?!0000)\d{4}(?![\w-])|\b(?:ssn|ss\s?#|social security)\D{0,20}(?!000|666|9)\d{3}[- ]?\d{2}[- ]?\d{4}(?!\d)', re.IGNORECASE)
LINE_COMMENT = {'html': '<!--', 'ruby': '#', 'rails': '#', 'django': '#', 'python': '#', 'cirq': '#', 'qiskit': '#', 'vyper': '#', 'asm': '#', 'nasm': ';', 'wasm': ';;', 'postgresql': '--'}
HAZARDS = {'eval': 'high', 'exec': 'high'}


def scan(language, code, scanners=True):
    """Return {'findings','scanners'}: leads sorted by level, and what looked."""
    name = language['name']
    findings = [_finding('secret in code', 'high', _line(code, match.start()), 'Move it out of the code, and replace it if it was ever shared.', 'built-in') for match in SECRET.finditer(code)]
    bare, used = _without_comments(name, code), []
    if name in PYTHON:
        findings += _python(code)
    if name in PYTHON or name in RULES:
        used.append('built-in rules')
    if name in RULES:
        for rule, level, pattern, fix in RULES[name]:
            flags = re.DOTALL | (re.IGNORECASE if name == 'postgresql' else 0)
            findings += [_finding(rule, level, _line(bare, match.start() + len(match.group()) - len(match.group().lstrip())), fix, 'built-in') for match in re.finditer(pattern, bare, flags)]
        if name in ('solidity', 'vyper'):
            findings += _reentrancy(name, bare)
    if scanners:
        for tool, languages, reader in (('slither', ('solidity',), _slither), ('bandit', PYTHON, _bandit)):
            if name in languages and shutil.which(tool):
                found, problem = reader(language, code)
                used.append(tool if problem is None else f'{tool} failed: {problem}')
                findings += found
    seen, unique = set(), []
    for item in sorted(findings, key=lambda item: (LEVELS.index(item['level']), item['line'])):
        if (item['rule'], item['line']) not in seen:
            seen.add((item['rule'], item['line']))
            unique.append(item)
    return {'findings': unique[:50], 'scanners': used or ['secrets only: there are no other rules for this language']}


def refuse_personal(*texts):
    """Memory, projects and files are read by many agents and models, and stay. An identity number has no place there."""
    if any(PERSONAL.search(text) for text in texts if isinstance(text, str)):
        raise ValueError('this holds what looks like a Social Security number, which PoI does not keep. Leave it out, and write it by hand on the official form that needs it. For an example use 000-00-0000')


def _finding(rule, level, line, fix, source):
    return {'rule': rule, 'level': level, 'line': line, 'fix': fix, 'source': source}


def _line(text, position):
    return text.count('\n', 0, position) + 1


def _without_comments(name, code):
    """Blank out comments, keeping every line number and all strings."""
    marker = re.escape(LINE_COMMENT.get(name, '//'))
    block = '' if name in LINE_COMMENT and name != 'postgresql' else r'|/\*.*?\*/'
    pattern = re.compile(rf'''("(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')|{marker}[^\n]*{block}''', re.DOTALL)
    return pattern.sub(lambda match: match.group(1) or re.sub(r'[^\n]', ' ', match.group()), code)


def _reentrancy(name, code):
    """State changed after money or control has left the contract, in a function without a lock."""
    if name == 'solidity':
        starts, call = list(re.finditer(r'\bfunction\s+(\w+)', code)), r'\.(?:call|send|transfer)\s*(?:\{[^}]*\})?\s*\('
        locked, change = r'\bnonReentrant\b', r'(?m)^\s*(?:delete\s+\w+|\w+(?:\[[^\]]*\]|\.\w+)+\s*(?:[-+*/]?=(?!=)|\+\+|--))'
    else:
        starts, call = list(re.finditer(r'(?m)^def\s+(\w+)', code)), r'\b(?:raw_call|send|extcall)\b'
        locked, change = r'@nonreentrant', r'(?m)^\s*self\.[\w.\[\]]+\s*[-+*/]?=(?!=)'
    findings = []
    for index, start in enumerate(starts):
        end = starts[index + 1].start() if index + 1 < len(starts) else len(code)
        body = code[start.start():end]
        first = re.search(call, body)
        before = code[(starts[index - 1].end() if index else 0):start.start()] if name == 'vyper' else body
        if first and not re.search(locked, before) and (later := re.compile(change).search(body, first.end())):
            line = _line(code, start.start() + later.end())
            findings.append(_finding('possible re-entrancy', 'high', line, f'{start.group(1)} changes state after an outside call. Change it before the call, or add a lock.', 'built-in'))
    return findings


def _python(code):
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return []
    findings = []

    def add(node, rule, level, fix):
        findings.append(_finding(rule, level, node.lineno, fix, 'built-in'))
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name, keywords = ast.unparse(node.func), {item.arg: item.value for item in node.keywords}

        def is_(key, value):
            return isinstance(keywords.get(key), ast.Constant) and keywords[key].value is value
        built = node.args and (isinstance(node.args[0], ast.JoinedStr) or isinstance(node.args[0], ast.BinOp) or isinstance(node.args[0], ast.Call) and ast.unparse(node.args[0].func).endswith('.format'))
        if name in HAZARDS and node.args and not isinstance(node.args[0], ast.Constant):
            add(node, f'{name} of changing text', HAZARDS[name], 'Use ast.literal_eval, json, or a table of allowed functions.')
        elif is_('shell', True) or name in ('os.system', 'os.popen'):
            add(node, 'shell command', 'high' if built or node.args and not isinstance(node.args[0], ast.Constant) else 'medium', 'Pass a list of arguments to subprocess.run, without shell=True.')
        elif name in ('pickle.load', 'pickle.loads', 'marshal.loads', 'dill.loads', 'shelve.open'):
            add(node, 'unsafe loading', 'high', 'Loading can run code. Use json for data that others can change.')
        elif name == 'yaml.load' and 'Safe' not in ast.unparse(node):
            add(node, 'unsafe loading', 'high', 'Use yaml.safe_load.')
        elif is_('verify', False) or name == 'ssl._create_unverified_context':
            add(node, 'certificate check off', 'high', 'Remove it, and trust the right certificate instead.')
        elif name.rpartition('.')[2] in ('execute', 'executemany', 'executescript') and built and re.search(SQL, ast.unparse(node.args[0]), re.IGNORECASE):
            add(node, 'SQL built from text', 'high', 'Pass values as parameters: execute("... WHERE id = ?", (value,)).')
        elif name in ('hashlib.md5', 'hashlib.sha1') and not is_('usedforsecurity', False):
            add(node, 'weak hash', 'low', 'Use hashlib.sha256, or hashlib.scrypt for passwords.')
        elif name == 'tempfile.mktemp':
            add(node, 'unsafe temporary file', 'medium', 'Use tempfile.NamedTemporaryFile or TemporaryDirectory.')
        elif name.endswith('.extractall') and 'filter' not in keywords and 'tar' in name.lower():
            add(node, 'archive can write anywhere', 'medium', "Pass filter='data'.")
    return findings


def _slither(language, code):
    return _tool(['slither', 'program' + language['extension'], '--json', 'report.json'], language, code, lambda report: [
        _finding(item['check'], {'High': 'high', 'Medium': 'medium'}.get(item['impact'], 'low'),
                 next((lines[0] for element in item['elements'] if (lines := element.get('source_mapping', {}).get('lines'))), 0), ' '.join(item['description'].split())[:300], 'slither')
        for item in report.get('results', {}).get('detectors', []) if item['impact'] != 'Optimization'])


def _bandit(language, code):
    return _tool(['bandit', '-q', '-f', 'json', '-o', 'report.json', 'program.py'], language, code, lambda report: [
        _finding(item['test_name'], item['issue_severity'].lower(), item['line_number'], item['issue_text'][:300], 'bandit')
        for item in report['results'] if item['issue_severity'].lower() in LEVELS])


def _tool(command, language, code, read):
    """Return (findings, None), or ([], problem). Both tools exit with an error code when they find something."""
    with tempfile.TemporaryDirectory(prefix='poi-scan-', ignore_cleanup_errors=True) as folder:
        work = Path(folder).resolve()
        (work/('program' + language['extension'])).write_text(code, 'utf-8', newline='\n')
        _, output = run(command, work, 120)
        try:
            return read(json.loads((work/'report.json').read_text('utf-8'))), None
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            return [], (output.splitlines() or [f'{type(error).__name__}: {error}'])[-1][:200]
