"""Packages of documents with blanks: the papers of a company, a patent draft, client contracts.

PoI fills blanks and nothing else. It refuses to guess a missing fact, marks every document as a draft
for the professional who has to review it, and never files, signs or sends anything.
"""
from __future__ import annotations
import html
import json
import re
from datetime import date
from pathlib import Path
from .paths import relative
from .security_scan import refuse_personal

DATA = Path(__file__).resolve().parent/'workshop_data'/'packages'
BLANK = re.compile(r'\{\{([^{}]*)\}\}')
FIELD = re.compile(r'[a-z][a-z0-9_]{0,59}')
KINDS = {'text': None, 'number': re.compile(r'\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?'), 'date': None}
LONGEST = 20_000  # characters of one fact, such as the description of an invention
MOST = 80
STYLE = ('body{font:11pt/1.5 Georgia,serif;max-width:46rem;margin:3rem auto;padding:0 1.5rem;color:#111;background:#fff}h1,h2,h3{font-family:"Segoe UI",sans-serif;line-height:1.25}h1{font-size:1.6rem}h2{font-size:1.2rem;margin-top:2rem}'
         'h3{font-size:1rem}table{border-collapse:collapse;width:100%;margin:1rem 0}th,td{border:1px solid #999;padding:.35rem .6rem;text-align:left;vertical-align:top}blockquote{margin:0 0 2rem;padding:.6rem 1rem;border:2px solid #8a5a00;background:#fff7e0}'
         'code{font-family:Consolas,monospace}@media print{body{margin:0;max-width:none}h2,h3{break-after:avoid}tr{break-inside:avoid}}')


def checked(given):
    """A package whose texts ask for exactly the fields it declares."""
    if not isinstance(given, dict) or set(given) - {'review', 'fields', 'files'} or not isinstance(given.get('fields'), dict) or not isinstance(given.get('files'), dict):
        raise ValueError('a package is an object with review (who has to check it), fields and files')
    review, fields, files = given.get('review'), {}, {}
    if not isinstance(review, str) or not 0 < len(review.strip()) <= 300:
        raise ValueError('say in review who has to check these documents before anyone relies on them')
    if not 1 <= len(given['files']) <= MOST or len(given['fields']) > MOST:
        raise ValueError(f'a package has 1 to {MOST} files and at most {MOST} fields')
    for name, field in given['fields'].items():
        if not FIELD.fullmatch(name) or not isinstance(field, dict) or set(field) - {'ask', 'kind', 'example'} or not isinstance(field.get('ask'), str) or not field['ask'].strip() or field.get('kind', 'text') not in KINDS or not isinstance(field.get('example', ''), str):
            raise ValueError(f'field {name!r} needs a name of small letters, digits and underscores, and ask (the question), with kind ({", ".join(KINDS)}) and example if useful')
        fields[name] = {'ask': ' '.join(field['ask'].split()), 'kind': field.get('kind', 'text'), **({'example': field['example']} if field.get('example') else {})}
    used = set()
    for file, text in given['files'].items():
        if not isinstance(text, str):
            raise ValueError(f'{file} must be text')
        for name in BLANK.findall(text):
            if name not in fields:
                raise ValueError(f'{file} has the blank {{{{{name}}}}}, which is not among the fields')
            used.add(name)
        files[relative(file)] = text
    if idle := sorted(set(fields) - used):
        raise ValueError(f'no file uses the field {idle[0]!r}')
    return {'review': review.strip(), 'fields': fields, 'files': files}


def built_in():
    """The packages that come with PoI: {name: title, summary, review, fields and files}."""
    found = {}
    for folder in sorted(DATA.iterdir()):
        about = json.loads((folder/'package.json').read_text('utf-8'))
        files = {path.name: path.read_text('utf-8') for path in sorted(folder.iterdir()) if path.name != 'package.json'}
        found[folder.name] = {'title': about['title'], 'summary': about['summary'], **checked({'review': about['review'], 'fields': about['fields'], 'files': files})}
    return found


def questions(package):
    """What a person has to answer, as the start of a facts file."""
    return {name: '' for name in package['fields']}


def _value(name, field, value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        value = str(value)
    if not isinstance(value, str) or len(value) > LONGEST:
        raise ValueError(f'{name} must be text of at most {LONGEST} characters')
    value = value.strip()
    if '{{' in value or '}}' in value:
        raise ValueError(f'{name} holds {{{{ or }}}}, which marks a blank')
    if field['kind'] == 'number' and value and not KINDS['number'].fullmatch(value):
        raise ValueError(f'{name} must be a number such as 10000000 or 10,000,000, without a currency sign')
    if field['kind'] == 'date' and value:
        try:
            value = date.fromisoformat(value).strftime('%B {}, %Y').format(date.fromisoformat(value).day)
        except ValueError:
            raise ValueError(f'{name} must be a date such as 2027-03-01') from None
    return value


def fill(package, facts, blanks=False, as_html=False):
    """Return {'files', 'blank'}. Without `blanks`, a missing fact stops everything; with it, the place stays visibly empty."""
    fields = package['fields']
    if not isinstance(facts, dict):
        raise ValueError('facts must be an object of names and values')
    if unknown := sorted(set(facts) - set(fields)):
        raise ValueError(f'this package has no field {unknown[0]!r}. Fields: {", ".join(fields)}')
    refuse_personal(*(str(value) for value in facts.values()))
    values = {name: _value(name, field, facts.get(name, '')) for name, field in fields.items()}
    missing = [name for name, value in values.items() if not value]
    if missing and not blanks:
        raise ValueError('these facts are missing: ' + '; '.join(f'{name} ({fields[name]["ask"]})' for name in missing) + '. Ask the person; never invent them. To leave visible blanks instead, ask for blanks')
    notice = f'> **Draft, {date.today().isoformat()}.** Prepared with a template, not by a lawyer, and not legal, tax or investment advice. {package["review"]}\n\n'
    files = {}
    for file, text in package['files'].items():
        text = BLANK.sub(lambda match: values[match[1]] or f'[BLANK: {fields[match[1]]["ask"]}]', text)
        document = file.endswith('.md')
        files[file] = notice + text if document else text
        if as_html and document:
            files[file.removesuffix('.md') + '.html'] = page(files[file])
    return {'files': files, 'blank': missing}


def _inline(text):
    text = re.sub(r'`([^`]+)`', r'<code>\1</code>', html.escape(text))
    text = re.sub(r'\*\*(.+?)\*\*', r'<strong>\1</strong>', text)
    return re.sub(r'\[([^\]]+)\]\((https://[^\s)]+)\)', r'<a href="\2">\1</a>', text)


def page(text):
    """The Markdown that the packages use, as one page that prints well: headings, lists, tables, quotes and paragraphs."""
    out, title = [], 'Document'
    for block in re.split(r'\n\s*\n', text.strip()):
        lines = block.splitlines()
        if match := re.match(r'(#{1,3}) (.+)', lines[0]):
            level = len(match[1])
            title = match[2] if level == 1 and title == 'Document' else title
            out.append(f'<h{level}>{_inline(match[2])}</h{level}>')
            lines = lines[1:]
        if not lines:
            continue
        if all(line.startswith('|') for line in lines) and len(lines) > 1:
            rows = [[cell.strip() for cell in re.split(r'(?<!\\)\|', line.strip().strip('|'))] for line in lines]
            out.append('<table><thead><tr>' + ''.join(f'<th>{_inline(cell)}</th>' for cell in rows[0]) + '</tr></thead><tbody>' + ''.join('<tr>' + ''.join(f'<td>{_inline(cell)}</td>' for cell in row) + '</tr>' for row in rows[2:]) + '</tbody></table>')
        elif all(line.startswith('> ') for line in lines):
            out.append('<blockquote>' + _inline(' '.join(line[2:] for line in lines)) + '</blockquote>')
        elif all(re.match(r'- |\s{2,}\S', line) for line in lines):
            out.append('<ul>' + ''.join(f'<li>{_inline(item)}</li>' for item in re.split(r'\n?^- ', '\n'.join(lines), flags=re.MULTILINE) if item.strip()) + '</ul>')
        else:  # numbered clauses keep the numbers that other clauses refer to
            out.append('<p>' + '<br>\n'.join(_inline(line) for line in lines) + '</p>')
    return f'<!doctype html>\n<html lang="en">\n<meta charset="utf-8">\n<meta name="viewport" content="width=device-width">\n<title>{html.escape(title)}</title>\n<style>{STYLE}</style>\n' + '\n'.join(out) + '\n</html>\n'
