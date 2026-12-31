"""Fill memory with sourced knowledge by topic area, so a local model can look facts up.

A topic file holds areas, each with papers a person or assistant has read, open questions, and
search phrases. More papers come from OpenAlex on request. Every entry names its source and what
kind of evidence it is, and is saved as an unverified note.
"""
from __future__ import annotations
import html
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from .ollama import OllamaError

TOPICS = Path(__file__).resolve().parent/'topics'
EVIDENCE = ('demonstrated', 'simulated', 'proposed', 'review')
API = 'https://api.openalex.org/works?'
# Journals and moderated preprint servers. General upload sites accept anything.
PREPRINTS = re.compile(r'arxiv|biorxiv|chemrxiv', re.IGNORECASE)
LIMIT = 20 * 1024 * 1024
CLASSIFY = ('Read this abstract and say what kind of evidence the paper reports. demonstrated: the authors measured it in an experiment. '
            'simulated: the authors only calculated or simulated it. proposed: theory or a design without results. review: it summarizes other work. unclear: the abstract does not say.')


class LibraryError(Exception):
    """Papers could not be fetched."""


def names():
    return sorted(path.stem for path in TOPICS.glob('*.json'))


def load(topic):
    """Read a built-in topic by name, or a topic file by path."""
    path = TOPICS/f'{topic}.json' if topic in names() else Path(topic)
    if not path.is_file():
        raise ValueError(f'no topic named {topic!r}; built in: {", ".join(names())}. Or give the path of your own topic file')
    try:
        document = json.loads(path.read_text(encoding='utf-8'))
        for area in document['areas']:
            if not re.fullmatch(r'[a-z0-9]+(-[a-z0-9]+)*', area['id']) or not isinstance(area['title'], str):
                raise ValueError('an area needs a title and an id of lower-case letters, digits and hyphens')
            for paper in area.get('papers', []):
                for key in ('source', 'title', 'year', 'venue', 'evidence', 'finding'):
                    if not paper[key]:
                        raise ValueError(f'{key} is empty in area {area["id"]}')
            for key in ('gaps', 'queries', 'terms'):
                if not isinstance(area.get(key, []), list) or not all(isinstance(item, str) and item for item in area.get(key, [])):
                    raise ValueError(f'{key} must be a list of texts in area {area["id"]}')
    except (KeyError, TypeError, AttributeError, ValueError) as error:
        raise ValueError(f'{path} is not a valid topic file: {error!r}') from None
    return document


def fetch(query, terms, opener=urllib.request.urlopen):
    """Find papers with an abstract that uses one of `terms`. Retracted papers are left out."""
    url = API + urllib.parse.urlencode({
        'search': query, 'per-page': 50, 'filter': 'has_abstract:true,is_retracted:false,type:article|preprint|review|conference-paper',
        'select': 'display_name,doi,publication_year,type,primary_location,abstract_inverted_index'})
    try:
        with opener(url, timeout=30) as response:
            body = response.read(LIMIT + 1)
        if len(body) > LIMIT:
            raise LibraryError('OpenAlex sent too much data')
        works = json.loads(body)['results']
    except urllib.error.HTTPError as error:
        raise LibraryError('OpenAlex is limiting requests; try again later' if error.code == 429 else f'OpenAlex answered with error {error.code}') from None
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise LibraryError(f'OpenAlex could not be read: {error}') from None
    papers = []
    for work in works:
        source = (work.get('primary_location') or {}).get('source') or {}
        venue, title = source.get('display_name') or '', plain(work.get('display_name') or '')
        words = sorted((place, word) for word, places in (work.get('abstract_inverted_index') or {}).items() for place in places)
        abstract = plain(' '.join(word for _, word in words))
        if not work.get('doi') or not title or not (source.get('type') in ('journal', 'conference') or PREPRINTS.search(venue)):
            continue
        if terms and not any(term.lower() in f'{title} {abstract}'.lower() for term in terms):
            continue
        papers.append({'source': work['doi'].removeprefix('https://doi.org/').lower(), 'title': title, 'year': work['publication_year'],
                       'venue': f'{venue} preprint' if PREPRINTS.search(venue) else venue, 'abstract': abstract})
    return papers


def plain(text):
    return ' '.join(re.sub(r'<[^>]+>', '', html.unescape(text)).split())


def classify(ollama, model, paper):
    """Ask a local model what kind of evidence an abstract describes."""
    reply = ollama.post('/api/chat', {
        'model': model, 'stream': False, 'think': False, 'options': {'temperature': 0, 'num_ctx': 4096, 'num_predict': 40},
        'format': {'type': 'object', 'properties': {'evidence': {'type': 'string', 'enum': [*EVIDENCE, 'unclear']}}, 'required': ['evidence']},
        'messages': [{'role': 'system', 'content': CLASSIFY}, {'role': 'user', 'content': f'{paper["title"]}\n\n{paper["abstract"][:5000]}'}]})
    try:
        kind = json.loads(reply['message']['content'])['evidence']
    except (KeyError, TypeError, ValueError):
        raise OllamaError(f'{model} did not classify the paper') from None
    return kind if kind in EVIDENCE else 'unclear'


def learn(service, document, only=None, more=0, ollama=None, model=None, find=fetch):
    """Save a topic's entries, and up to `more` further papers per area. Repeating adds only what is new."""
    areas = [area for area in document['areas'] if only in (None, area['id'])]
    if not areas:
        raise ValueError(f'no area named {only!r}; areas: {", ".join(area["id"] for area in document["areas"])}')
    summary = {}
    for area in areas:
        added = 0
        known = {paper['source'].lower() for paper in area.get('papers', [])}
        for paper in area.get('papers', []):
            added += _save(service, _subject(area, paper), f'Evidence: {paper["evidence"].upper()}. {paper["finding"]} Source: {_cite(paper)}')
        for number, gap in enumerate(area.get('gaps', []), 1):
            added += _save(service, f'{area["id"]}: open question {number}', f'{area["title"]}. {gap} Reviewed: {document.get("reviewed", "date not given")}')
        fetched = 0
        for query in area.get('queries', []) if more else []:
            for paper in find(query, area.get('terms', [])):
                subject = _subject(area, paper)
                if fetched >= more or paper['source'] in known or service.recall(subject)['notes']:
                    continue
                known.add(paper['source'])
                kind = f'{classify(ollama, model, paper).upper()} (judged from the abstract by {model}, may be wrong)' if model else 'NOT CLASSIFIED'
                fetched += _save(service, subject, f'Evidence: {kind}. Source: {_cite(paper)} Abstract: {paper["abstract"]}'[:10000])
        summary[area['id']] = {'added': added, 'fetched': fetched}
    return summary


def _cite(paper):
    source = paper['source'] if paper['source'].startswith('http') else f'https://doi.org/{paper["source"]}'
    return f'{paper["title"]} ({paper["year"]}, {paper["venue"]}) {source}'


def _subject(area, paper):
    name = paper['source'] if len(paper['source']) <= 80 else paper['title'][:80]
    return f'{area["id"]}: {name}'


def _save(service, subject, text):
    # Any version counts, so an entry that a person corrected or retracted is not put back.
    if any(note['content'] == text for note in service.notes.versions(service.namespace, subject, 50)):
        return 0
    service.remember(subject, text)
    return 1
