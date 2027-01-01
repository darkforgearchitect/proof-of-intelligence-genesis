"""Runs one experiment in its own process: `worker REQUEST RESULT`, both JSON files. Started by `runner`."""
from __future__ import annotations
import importlib
import json
import platform
import sys
from importlib import metadata
from pathlib import Path
from .catalog import EXPERIMENTS

PACKAGES = {'tensorflow': ('tensorflow-cpu', 'tensorflow')} | {name: (name,) for name in ('cirq-core', 'qsimcirq', 'openfermion', 'ply', 'tensorflow-quantum', 'numpy', 'scipy')}


def versions():
    found = {'python': platform.python_version()}
    for name, packages in PACKAGES.items():
        for package in packages:
            try:
                found[name] = metadata.version(package)
                break
            except metadata.PackageNotFoundError:
                pass
    return found


def main(request, result):
    asked = json.loads(Path(request).read_text('utf-8'))
    if asked is None:
        answer = {'versions': versions()}
    else:
        item = EXPERIMENTS[asked['experiment']]
        try:
            run = getattr(importlib.import_module('.' + item['module'], __package__), asked['experiment'].replace('-', '_'))
            results, checks, series, missing = run(**asked['settings'])
            answer = {'results': results, 'checks': checks, 'series': series, 'not_checked': missing, 'versions': versions()}
        except (ValueError, MemoryError) as error:
            answer = {'error': str(error) or 'out of memory'}
        except ModuleNotFoundError as error:
            answer = {'missing': error.name}
    Path(result).write_text(json.dumps(answer, allow_nan=False), 'utf-8')


if __name__ == '__main__':
    main(*sys.argv[1:])
