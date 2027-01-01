"""Start an experiment in its own process, and keep, check and repeat its record. Needs no extra packages itself."""
from __future__ import annotations
import hashlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from ..languages import start
from .catalog import EXPERIMENTS, INSTALL, settings_for

FORMAT = 'poi-simulation-1'
SECONDS = 600
TFQ_PYTHON = 'POI_TFQ_PYTHON'
ROOT = str(Path(__file__).resolve().parents[2])
MEANINGS = {'agrees': 'Every check agreed with an independent value. This is a simulation, not a measurement on a device.', 'disagrees': 'At least one check failed, so do not rely on the results.',
            'unchecked': 'Nothing independent was available to compare with.'}


def execute(request, python=None, seconds=SECONDS):
    """Let `python` (this one unless named) run one request in an empty folder, and return its answer."""
    python = python or sys.executable
    fixed = {'PYTHONPATH': os.pathsep.join(filter(None, [ROOT, os.environ.get('PYTHONPATH')])), 'PYTHONIOENCODING': 'utf-8', 'MPLBACKEND': 'Agg',
             'TF_CPP_MIN_LOG_LEVEL': '3', 'TF_USE_LEGACY_KERAS': '1', 'TF_ENABLE_ONEDNN_OPTS': '0'}  # oneDNN changes the rounding between runs
    with tempfile.TemporaryDirectory(prefix='poi-simulation-', ignore_cleanup_errors=True) as folder:
        asked, answer = Path(folder)/'request.json', Path(folder)/'result.json'
        asked.write_text(json.dumps(request), 'utf-8')
        code, _, errors = start([str(python), '-m', 'poi_node.simulation.worker', str(asked), str(answer)], folder, seconds, fixed=fixed)
        if code is None:
            raise ValueError(f'the simulation did not finish within {seconds} s')
        if code != 0 or not answer.is_file():
            last = errors.strip().splitlines()[-1:] or ['it gave no reason; it may have run out of memory']
            raise ValueError(f'the simulation stopped with code {code}: {last[0][:500]}')
        return json.loads(answer.read_text('utf-8'))


def fingerprint(record):
    """SHA-256 of everything except the running time and itself. It finds changes; it does not say who made the record."""
    kept = {key: value for key, value in record.items() if key not in ('sha256', 'seconds')}
    return hashlib.sha256(json.dumps(kept, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')).hexdigest()


def run(experiment, given=(), python=None, tfq_python=None, seconds=SECONDS):
    """Return the record of one simulation."""
    settings = settings_for(experiment, given)
    quantum = settings.get('engine') == 'tfq'
    if quantum:
        python = tfq_python or os.environ.get(TFQ_PYTHON) or python
    started = time.monotonic()
    answer = execute({'experiment': experiment, 'settings': settings}, python, seconds)
    if 'missing' in answer:
        raise ValueError(f'{experiment} needs {answer["missing"]}, which is not installed. ' + (f'TensorFlow Quantum needs its own Python on Linux or macOS; name it with --tfq-python or {TFQ_PYTHON}' if quantum else f'Install: {INSTALL}'))
    if 'error' in answer:
        raise ValueError(answer['error'])
    checks = answer['checks']
    verdict = 'unchecked' if not checks else 'agrees' if all(item['ok'] for item in checks) else 'disagrees'
    record = {'format': FORMAT, 'evidence': 'simulated', 'experiment': experiment, 'title': EXPERIMENTS[experiment]['title'], 'settings': settings, 'verdict': verdict, 'meaning': MEANINGS[verdict],
              **answer, 'limits': EXPERIMENTS[experiment]['limits']}
    return {**record, 'sha256': fingerprint(record), 'seconds': round(time.monotonic() - started, 1)}


def load(text):
    try:
        record = json.loads(text)
    except ValueError:
        raise ValueError('this is not a simulation record') from None
    if not isinstance(record, dict) or record.get('format') != FORMAT:
        raise ValueError('this is not a simulation record')
    if fingerprint(record) != record.get('sha256'):
        raise ValueError('this record was changed after it was made')
    return record


def replay(record, changed=(), tolerance=1e-3, **options):
    """Run a record again, optionally with other settings such as engine=tfq, and list the results that differ."""
    settings = {**record['settings'], **{name: value for name, _, value in (item.partition('=') for item in changed)}}
    again = run(record['experiment'], settings, **options)
    before, after = (dict(_flat(item['results'])) for item in (record, again))
    different = [{'result': name, 'before': before.get(name), 'now': after.get(name)} for name in sorted({*before, *after}) if not _close(before.get(name), after.get(name), tolerance)]
    return {'same': not different, 'tolerance': tolerance, 'compared': len(before), 'different': different, 'now': again}


def _flat(value, name=''):
    items = value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else None
    if items is None:
        yield name, value
    else:
        for key, item in items:
            yield from _flat(item, f'{name}.{key}' if name else str(key))


def _close(one, other, tolerance):
    if type(one) is type(other) is float:
        return abs(one - other) <= tolerance * max(1, abs(one), abs(other))
    return one == other


def note(record):
    """The subject and text under which memory keeps a record. It names the settings, so that anyone can repeat it."""
    settings = dict(record['settings'])
    if 'qasm' in settings:
        settings['qasm'] = 'sha256 ' + hashlib.sha256(settings['qasm'].encode('utf-8')).hexdigest()
    key = hashlib.sha256(json.dumps(settings, sort_keys=True).encode('utf-8')).hexdigest()[:8]
    agreed = sum(item['ok'] for item in record['checks'])
    text = (f'SIMULATED on a classical computer, not measured on a device. {record["title"]}. Verdict: {record["verdict"]} ({agreed} of {len(record["checks"])} checks agreed). '
            f'Results: {json.dumps(record["results"])}. Settings: {json.dumps(settings)}. Limits: {record["limits"]} Record sha256 {record["sha256"]}.')
    return f'Simulation {record["experiment"]} {key}', text
