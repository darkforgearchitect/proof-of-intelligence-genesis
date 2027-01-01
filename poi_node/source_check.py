"""Check one source file without running it. Started as a separate process, because it imports libraries.

Usage: source_check.py KIND FILE [MODULE ...], where KIND is python, django, sql, wat, qasm, qsharp or html.
Prints what is wrong and exits with 1, or prints nothing and exits with 0.
"""
import ast
import difflib
import importlib
import importlib.util
import inspect
import re
import sys
from html.parser import HTMLParser


# Standard-library modules that open a window, a browser or a test run when imported.
NEVER_IMPORT = {'antigravity', 'this', 'idlelib', 'turtledemo', 'test', '__main__', '__phello__', '__hello__'}


def python(source, modules):
    """Syntax, plus modules, names and arguments that do not exist.

    Imports only the standard library and the listed libraries, never another module the source names.
    """
    tree = ast.parse(source)
    nodes = list(ast.walk(tree))
    known, problems = {}, []

    def report(node, text):
        problems.append((node.lineno, f'line {node.lineno}: {text}'))
    # An import inside try is how a program copes with a missing module.
    # A program that asks which system it runs on may use names that this system lacks.
    portable = re.search(r'\b(?:sys\.platform|os\.name|platform\.\w+\(|hasattr\(|_WINDOWS\b)', source) is not None
    guarded = {id(inner) for node in nodes if isinstance(node, ast.Try) for inner in ast.walk(node)}
    imported = []
    try:
        with open('poi-own-modules.txt', encoding='utf-8') as names:
            own = set(names.read().split())
    except FileNotFoundError:
        own = set()
    for node in nodes:
        if isinstance(node, ast.Import):
            imported += [(node, item.name.partition('.')[0]) for item in node.names]
        elif isinstance(node, ast.ImportFrom) and not node.level:
            imported.append((node, node.module.partition('.')[0]))
    for node, root in imported:
        if root not in own and root not in sys.stdlib_module_names and id(node) not in guarded and root != '__main__' and importlib.util.find_spec(root) is None:
            report(node, f'no module named {root!r} is installed here. Check that it really exists before you install it, or use the standard library')
    modules = {*modules, *(sys.stdlib_module_names - NEVER_IMPORT)} - own
    for node in nodes:
        if isinstance(node, ast.Import):
            for item in node.names:
                if item.name.partition('.')[0] in modules:
                    try:
                        module = importlib.import_module(item.name)
                    except ImportError as error:
                        if item.name.partition('.')[0] not in sys.stdlib_module_names:  # some exist on one system only
                            report(node, error)
                    except Exception:  # it needs something this computer lacks, so nothing is known about it
                        continue
                    else:
                        root = item.name.partition('.')[0]
                        known[item.asname or root] = module if item.asname else sys.modules[root]
        elif isinstance(node, ast.ImportFrom) and not node.level and (node.module or '').partition('.')[0] in modules:
            for item in node.names:
                if item.name == '*':
                    continue
                try:
                    module = importlib.import_module(node.module)
                    if not hasattr(module, item.name):
                        importlib.import_module(f'{node.module}.{item.name}')
                    known[item.asname or item.name] = getattr(module, item.name)
                except ImportError:
                    if node.module in sys.modules and id(node) not in guarded:
                        report(node, f'{node.module} has no {item.name!r}{_instead(sys.modules[node.module], item.name)}')
                except Exception:
                    continue
    # A name bound more than once could be anything, so nothing is said about it.
    bound = [node.id for node in nodes if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load)]
    bound += [node.arg for node in nodes if isinstance(node, ast.arg)]
    bound += [node.name for node in nodes if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
    known = {name: value for name, value in known.items() if name not in bound}

    def resolve(node):
        """The library object an expression names, or None when that is not certain."""
        if isinstance(node, ast.Name):
            return known.get(node.id)
        if isinstance(node, ast.Attribute):
            parent = resolve(node.value)
            if inspect.ismodule(parent) or inspect.isclass(parent):
                return getattr(parent, node.attr, None)
        return None
    made = {}  # variable: the library class it was created from
    for node in nodes:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) and isinstance(node.value, ast.Call):
            kind = resolve(node.value.func)
            if inspect.isclass(kind) and bound.count(node.targets[0].id) == 1:
                made[node.targets[0].id] = kind
    for node in nodes:
        if isinstance(node, ast.Attribute):
            parent = resolve(node.value)
            if (inspect.ismodule(parent) or inspect.isclass(parent)) and not hasattr(parent, node.attr):
                if id(node) in guarded or not isinstance(node.ctx, ast.Load) or node.attr.startswith('_') or portable and parent.__name__.partition('.')[0] in sys.stdlib_module_names:
                    continue
                report(node, f'{parent.__name__} has no {node.attr!r}{_instead(parent, node.attr)}')
            elif isinstance(node.value, ast.Name) and node.value.id in made and isinstance(node.ctx, ast.Load) and _lacks(made[node.value.id], node.attr):
                report(node, f'{made[node.value.id].__name__} has no {node.attr!r}{_instead(made[node.value.id], node.attr)}')
        elif isinstance(node, ast.Call) and not any(isinstance(item, ast.Starred) for item in node.args) and all(item.arg for item in node.keywords):
            target, extra = resolve(node.func), 0
            if target is None and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) and node.func.value.id in made:
                target = inspect.getattr_static(made[node.func.value.id], node.func.attr, None)
                target, extra = (target, 1) if inspect.isfunction(target) else (None, 0)
            if not callable(target):
                continue
            try:
                signature = inspect.signature(target)
            except (TypeError, ValueError):
                continue
            try:
                signature.bind(*[None] * (len(node.args) + extra), **{item.arg: None for item in node.keywords})
            except TypeError as error:
                report(node, f'{ast.unparse(node.func)}: {error}')
    return [text for _, text in sorted(set(problems))]


def _instead(owner, name):
    names = {item.lower(): item for item in dir(owner) if not item.startswith('_')}
    close = difflib.get_close_matches(name.lower(), names, 3, 0.6)
    return f'; did you mean {", ".join(names[item] for item in close)}?' if close else ''


def _lacks(kind, name):
    """True only when no class in the hierarchy defines the name, sets it on self, or answers for unknown names."""
    if hasattr(kind, name) or any('__getattr__' in vars(base) or '__getattribute__' in vars(base) for base in kind.__mro__[:-1]):
        return False
    for base in kind.__mro__[:-1]:
        try:
            if re.search(rf'\bself\.{re.escape(name)}\b', inspect.getsource(base)):
                return False
        except (OSError, TypeError):
            return False
    return True


def django(source, modules):
    """Names and arguments as for Python, with Django started, plus queries on models that this file defines."""
    from django.conf import settings
    settings.configure(INSTALLED_APPS=[f'django.contrib.{name}' for name in ('admin', 'auth', 'contenttypes', 'sessions', 'messages', 'staticfiles', 'sites', 'flatpages', 'redirects', 'sitemaps', 'humanize')])
    import django
    django.setup()
    from django.db.models import Manager
    problems, tree = python(source, modules), ast.parse(source)
    if re.search(r'\bobjects\s*[:=]|\bManager\b|as_manager|from_queryset', source):
        return problems  # a manager of its own may have any method
    own = {node.name for node in ast.walk(tree) if isinstance(node, ast.ClassDef)}
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Attribute) and node.value.attr == 'objects' and isinstance(node.value.value, ast.Name) and node.value.value.id in own and not hasattr(Manager, node.attr):
            problems.append(f'line {node.lineno}: {node.value.value.id}.objects has no {node.attr!r}{_instead(Manager, node.attr)}')
    return problems


def sql(source, _):
    import pglast
    try:
        pglast.parse_sql(source)
        pglast.parse_plpgsql(source)
    except pglast.parser.ParseError as error:
        place = error.args[1] if len(error.args) > 1 else None
        where = f'line {source.count(chr(10), 0, place) + 1}: ' if isinstance(place, int) else ''
        return [f'{where}{error.args[0]}']
    return []


def wat(source, _):
    import wasmtime
    try:
        wasmtime.Module.validate(wasmtime.Engine(), wasmtime.wat2wasm(source))
    except wasmtime.WasmtimeError as error:
        return [str(error)]
    return []


def qasm(source, _):
    from qdk import openqasm
    return [str(item) for item in openqasm.analyze(source).diagnostics if 'error' in str(item.severity).lower()]


def qsharp(source, _):
    from qdk import qsharp as compiler
    compiler.init()
    try:
        compiler.eval(source)
    except compiler.QSharpError as error:
        return [str(error)]
    return []


class Page(HTMLParser):
    """Follows the elements of a page. Only what every browser agrees on is reported."""
    EMPTY = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'source', 'track', 'wbr'}
    OPTIONAL = {'html', 'head', 'body', 'p', 'li', 'dt', 'dd', 'option', 'optgroup', 'thead', 'tbody', 'tfoot', 'tr', 'td', 'th', 'colgroup', 'caption', 'rt', 'rp'}
    DRAWING = {'svg', 'math'}  # other rules hold inside these

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.open, self.ids, self.problems, self.seen, self.labels, self.fields, self.named, self.drawing = [], {}, [], set(), set(), [], [], 0

    def report(self, text, line=None):
        self.problems.append((line or self.getpos()[0], text))

    def handle_starttag(self, tag, attributes):
        line, given = self.getpos()[0], dict(attributes)
        if name := given.get('id'):
            if name in self.ids:
                self.report(f'the id {name!r} is already used in line {self.ids[name]}')
            self.ids.setdefault(name, line)
        self.seen.add(tag)
        self.drawing += tag in self.DRAWING
        if self.drawing:
            if tag in self.DRAWING:
                self.open.append((tag, line))
            return
        if tag == 'html' and not given.get('lang'):
            self.report('html needs a lang, such as lang="en"')
        if tag == 'img' and 'alt' not in given:
            self.report('img needs an alt text, or alt="" when it is decoration')
        if tag == 'label' and given.get('for'):
            self.labels.add(given['for'])
        name = given.get('aria-label') or given.get('aria-labelledby') or given.get('title')
        if tag in ('select', 'textarea') or tag == 'input' and (given.get('type') or 'text').lower() not in ('hidden', 'submit', 'reset', 'button', 'image'):
            if not name and not any(outer == 'label' for outer, _ in self.open):
                self.fields.append((line, tag, given.get('id')))
        if tag == 'button':
            self.named.append([line, bool(name)])
        elif tag == 'img' and given.get('alt') or name:
            self._name()
        if tag not in self.EMPTY:
            self.open.append((tag, line))

    def handle_startendtag(self, tag, attributes):
        drawing = self.drawing
        self.handle_starttag(tag, attributes)
        if tag in self.DRAWING:
            self.open.pop()
            self.drawing = drawing

    def handle_endtag(self, tag):
        if self.drawing and tag not in self.DRAWING:
            return
        self.drawing -= tag in self.DRAWING and self.drawing > 0
        if tag == 'button' and self.named:
            line, named = self.named.pop()
            if not named:
                self.report('button needs a text or an aria-label', line)
        if tag not in (names := [name for name, _ in self.open]):
            if tag not in ('p', 'br'):
                self.report(f'</{tag}> closes nothing')
            return
        for name, line in self.open[len(names) - names[::-1].index(tag):]:
            if name not in self.OPTIONAL:
                self.report(f'<{name}> is not closed before </{tag}>', line)
        del self.open[len(names) - 1 - names[::-1].index(tag):]

    def handle_data(self, text):
        if text.strip() and not (self.open and self.open[-1][0] in ('script', 'style')):
            self._name()

    def _name(self):
        if self.named:
            self.named[-1][1] = True

    def finish(self):
        self.close()
        for name, line in self.open:
            if name not in self.OPTIONAL:
                self.report(f'<{name}> is never closed', line)
        for line, tag, name in self.fields:
            if name not in self.labels:
                self.report(f'{tag} needs a label with for="{name or "ITS-ID"}", or an aria-label', line)
        for needed in ('html', 'title'):
            if needed not in self.seen:
                self.report(f'there is no <{needed}>', 1)
        return [f'line {line}: {text}' for line, text in sorted(set(self.problems))]


def html(source, _):
    page = Page()
    page.feed(source)
    return page.finish()


def main(argv):
    kind, file, *modules = argv
    with open(file, encoding='utf-8') as stream:
        source = stream.read()
    try:
        problems = {'python': python, 'django': django, 'sql': sql, 'wat': wat, 'qasm': qasm, 'qsharp': qsharp, 'html': html}[kind](source, modules)
    except SyntaxError as error:
        problems = [f'line {error.lineno}: {error.msg}: {(error.text or "").strip()}']
    sys.stdout.reconfigure(encoding='utf-8')
    print('\n'.join(problems), end='')
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
