"""Measure local models on this computer and keep the settings that really are better.

Only PoI's own request settings change (model, context size, processor threads, graphics use). Ollama's
configuration and Windows are never touched. Every measurement and change is kept in tuning.json.
"""
from __future__ import annotations
import json
import os
import statistics
import time
import uuid
from pathlib import Path
from .hardware import GB, detect, memory
from .ollama import CONTEXT, Ollama, OllamaError

FILE = 'tuning.json'
SMALLEST = 2048
CONTEXTS = (8192, 16384)
BETTER = 0.90  # a change must bring the time of a typical answer below this share of the old time
SLOWER = 1.15  # a larger context may cost this much time, because it lets the model see more
WORDS = ('signal', 'river', 'copper', 'window', 'garden', 'engine', 'paper', 'winter', 'lattice', 'market', 'bridge', 'silver')


def computer():
    """Changes when the settings of another computer were copied or restored here."""
    return f'{os.cpu_count()} threads, {round(memory()[0] / GB)} GB'


def reserve():
    """Memory that must stay free for everything else."""
    return max(2 * GB, memory()[0] // 8)


def read(state):
    try:
        document = json.loads((Path(state)/FILE).read_text('utf-8'))
        if isinstance(document, dict) and document.get('computer') == computer():
            return document
    except (OSError, ValueError):
        pass
    return {'computer': computer(), 'changes': []}


def write(state, document):
    path = Path(state)/FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_name(f'{FILE}.{uuid.uuid4().hex}')
    new.write_text(json.dumps({**document, 'changes': document['changes'][-200:]}, indent=2), 'utf-8')
    os.replace(new, path)


def record(state, what, why):
    document = read(state)
    document['changes'].append({'at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'what': what, 'why': why})
    write(state, document)


def chosen(state, model=None):
    """The tuned {'model','context','options'} for this computer, or None. Another model needs its own tuning."""
    document = read(state)
    found = document.get('chosen')
    return found if found and model in (None, found['model']) else document.get('models', {}).get(model)


def tuned(state, model=None, context=None, url=None, timeout=600, speech=False):
    """Return (client, model). What the user names always wins over what was measured.

    Speech requests cannot name settings, so with the microphone on every request uses Ollama's defaults:
    other settings would make Ollama load the whole model again each time the user speaks.
    """
    found = None if speech else chosen(state, model)
    model = model or (found or chosen(state) or {}).get('model')
    options = {'options': found['options']} if found and context is None else {}
    return Ollama(*([url] if url else []), timeout=timeout, context=context or (found['context'] if found else CONTEXT), **options), model


def installed(ollama):
    """Chat models on this computer, smallest first, as (name, bytes on disk)."""
    def talks(item):
        abilities = item['capabilities'] if 'capabilities' in item else ollama.post('/api/show', {'model': item['name']}).get('capabilities', [])
        return 'completion' in abilities
    return sorted(((item['name'], item.get('size', 0)) for item in ollama.get('/api/tags').get('models', []) if talks(item)), key=lambda item: item[1])


def measure(ollama, model, context, options, tokens=64):
    """Time one request with text the model has not seen. `seconds` is a typical answer: 600 tokens read, 300 written."""
    client = Ollama(ollama.url, ollama.timeout, context, options)
    text = f'{uuid.uuid4().hex} ' + ' '.join(WORDS[(i * i + i // 5) % len(WORDS)] for i in range(420))
    reply = client.post('/api/chat', {'model': model, 'stream': False, 'think': False, 'options': {'num_predict': tokens, 'temperature': 0},
                                      'messages': [{'role': 'user', 'content': f'{text}\n\nWrite a story of at least 200 words that uses some of these words.'}]}, patient=False)
    free = memory()[1]
    try:
        reading, writing = (reply[f'{part}_count'] / reply[f'{part}_duration'] * 1e9 for part in ('prompt_eval', 'eval'))
    except (KeyError, ZeroDivisionError) as error:
        raise OllamaError('Ollama did not report its speed') from error
    return {'model': model, 'context': context, 'options': options, 'load_seconds': round(reply.get('load_duration', 0) / 1e9, 1), 'read_per_second': round(reading, 1), 'write_per_second': round(writing, 1),
            'free_memory_gb': round(free / GB, 1), 'seconds': round(600 / reading + 300 / writing, 1)}


class Tuner:
    def __init__(self, state, ollama, say=lambda text: None):
        self.state, self.ollama, self.say, self.measured = state, ollama, say, []

    def _try(self, model, context, options, times=2):
        """The best of a few runs, because other programs can only slow a run down. None when it does not work here."""
        name = ', '.join(f'{key} {value}' for key, value in options.items()) or 'automatic'
        try:
            best = min((measure(self.ollama, model, context, options) for _ in range(times)), key=lambda item: item['seconds'])
        except OllamaError as error:
            self.measured.append({'model': model, 'context': context, 'options': options, 'error': str(error)[:300]})
            self.say(f'{model}, context {context}, {name}: does not work here')
            return None
        self.measured.append(best)
        self.say(f'{model}, context {context}, {name}: writes {best["write_per_second"]} tokens a second, {best["free_memory_gb"]} GB of memory left')
        return best

    def model(self):
        """The largest installed model that fits in memory and still writes at least 5 tokens a second, else the fastest."""
        room = memory()[0] - reserve()
        fits = [name for name, size in installed(self.ollama) if size * 1.2 < room]
        if not fits:
            raise ValueError('no installed Ollama chat model fits in memory; install one, e.g. ollama pull gemma4:e2b')
        if len(fits) == 1:
            return fits[0]
        tried = [run for name in fits if (run := self._try(name, CONTEXT, {}, 1))]
        if not tried:
            raise OllamaError('no installed model answered')
        quick = [run for run in tried if run['write_per_second'] >= 5 and run['free_memory_gb'] * GB >= reserve()]
        return (quick[-1] if quick else min(tried, key=lambda run: run['seconds']))['model']

    def tune(self, model=None, default=True):
        """Measure, choose, then measure the choice against the starting point again before keeping it.

        With `default` off, the settings are kept for this model without making it the one used when none is named.
        """
        began, hardware = time.monotonic(), detect(self.state)
        model = model or self.model()
        start = self._try(model, CONTEXT, {})
        if start is None:
            raise OllamaError(self.measured[-1]['error'])
        best = start
        cores = hardware['cores'] or hardware['threads']
        ways = [{'num_thread': count} for count in dict.fromkeys((cores, hardware['threads'], max(2, cores // 2)))]
        if hardware['graphics']:
            ways.append({'num_gpu': 0})  # shows whether graphics really helps
        for options in ways:
            run = self._try(model, CONTEXT, options)
            if run and run['seconds'] < start['seconds'] * BETTER and run['seconds'] < best['seconds']:
                best = run
        if best['free_memory_gb'] * GB < reserve():
            best = self._try(model, SMALLEST, best['options']) or best
        else:
            for context in CONTEXTS:
                run = self._try(model, context, best['options'])
                if run is None or run['free_memory_gb'] * GB < reserve() or run['seconds'] > start['seconds'] * SLOWER:
                    break
                best = {**run, 'seconds': min(run['seconds'], best['seconds'])}
        why = 'the automatic settings were best'
        settings = {'context': best['context'], 'options': best['options']}
        if settings != {'context': CONTEXT, 'options': {}}:
            before, after = self._try(model, CONTEXT, {}), self._try(model, best['context'], best['options'])
            limit = SLOWER if best['context'] > CONTEXT else 1 if best['context'] < CONTEXT else BETTER
            if before and after and (after['seconds'] <= before['seconds'] * limit or best['context'] < CONTEXT):
                why, best = f'a typical answer takes {after["seconds"]} s, with automatic settings {before["seconds"]} s; the model sees {best["context"]} tokens', after
            else:
                settings, best, why = {'context': CONTEXT, 'options': {}}, before or start, 'the measured gain did not hold when measured again, so nothing changed'
        choice = {'model': model, **settings, 'write_per_second': best['write_per_second'], 'seconds': best['seconds'], 'ollama': self.ollama.get('/api/version').get('version')}
        document = read(self.state)
        document.update(hardware=hardware, measured=self.measured, tuned_at=int(time.time()), models={**document.get('models', {}), model: choice})
        if default or not document.get('chosen') or document['chosen']['model'] == model:
            document['chosen'] = choice
        write(self.state, document)
        record(self.state, f'tuned {model}: context {choice["context"]}, {choice["options"] or "automatic"}', why)
        return {'chosen': choice, 'why': why, 'minutes': round((time.monotonic() - began) / 60, 1), 'measured': self.measured, 'hardware': hardware}


class Steward:
    """Keeps a running client within the memory that is free now. Cheap: at most one look every few seconds."""

    def __init__(self, state, ollama, model, every=20, fixed=False, say=lambda text: None):
        self.state, self.ollama, self.model, self.every, self.fixed, self.say = state, ollama, model, every, fixed, say
        self.full, self.looked, self.low = ollama.context, None, False

    def look(self):
        """Lower the context when memory runs out, and restore it when there is room again. Return what is wrong, or ''."""
        now = time.monotonic()
        if self.looked is not None and now - self.looked < self.every:
            return ''
        self.looked = now
        total, free = memory()
        small = min(self.full, SMALLEST)
        if free < min(GB, total // 16):
            if not self.low:
                self.low = True
                self._change(small, f'only {free / GB:.1f} GB of memory is free')
            return f'Only {free / GB:.1f} GB of memory is free. Close programs you do not need.'
        if self.low and free > reserve():
            self.low = False
            self._change(self.full, f'{free / GB:.1f} GB of memory is free again')
        return ''

    def _change(self, context, why):
        if self.fixed or context == self.ollama.context:
            return
        self.ollama.context = context
        record(self.state, f'context {context}', why)
        self.say(f'The model now sees {context} tokens: {why}.')

    def slow(self):
        """Whether recent answers were far slower than when this model was tuned."""
        found, recent = chosen(self.state, self.model), list(self.ollama.speeds)
        return bool(found and len(recent) >= 5 and statistics.median(recent) < found['write_per_second'] * 0.6)


def needs_tuning(state, ollama, model=None):
    """Why settings should be measured (again), or ''."""
    found = chosen(state, model)
    if found is None:
        return 'nothing has been measured on this computer yet'
    names = [item['name'] for item in ollama.get('/api/tags').get('models', [])]
    if found['model'] not in names:
        return f'{found["model"]} is no longer installed'
    version = ollama.get('/api/version').get('version')
    return f'Ollama changed from {found["ollama"]} to {version}' if version != found['ollama'] else ''


def idle(ollama):
    """No model is loaded, so nobody has used one for some minutes."""
    return not ollama.get('/api/ps').get('models')
