"""Simulate quantum circuits, molecules, materials models and hybrid learning, and check every result.

Uses Cirq, qsim, OpenFermion and TensorFlow, and TensorFlow Quantum where it exists. Prints JSON.
"""
from __future__ import annotations
import argparse
import json
import math
import sqlite3
import sys
from pathlib import Path
from .hardware import memory
from .memory_service import MemoryService
from .simulation.catalog import EXPERIMENTS, INSTALL, describe
from .simulation.common import COPIES
from .simulation.runner import SECONDS, TFQ_PYTHON, execute, load, note, replay, run


def build_parser():
    parser = argparse.ArgumentParser(prog='python -m poi_node.simulate', description='Checked quantum and learning simulations')
    parser.add_argument('--tfq-python', help=f'the Python that has TensorFlow Quantum (default: the {TFQ_PYTHON} environment variable)')
    parser.add_argument('--seconds', type=int, default=SECONDS, help='stop a simulation after this long (default %(default)s)')
    parser.add_argument('--state', default='private-poi-state', help='state directory for --remember')
    parser.add_argument('--namespace', default='quantum', help='memory namespace for --remember (default %(default)s)')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('list', help='show every experiment and its settings')
    commands.add_parser('status', help='show what is installed and how large a circuit fits in memory')
    one = commands.add_parser('run', help='run one experiment')
    one.add_argument('experiment', choices=list(EXPERIMENTS))
    one.add_argument('settings', nargs='*', metavar='NAME=VALUE')
    one.add_argument('--qasm', metavar='FILE', help='the OpenQASM 2.0 program for "circuit"')
    one.add_argument('--out', metavar='FILE', help='save the whole record; an existing file is never replaced')
    one.add_argument('--remember', action='store_true', help='also save the result to memory as an unverified note')
    again = commands.add_parser('replay', help='run a saved record again and compare')
    again.add_argument('file')
    again.add_argument('settings', nargs='*', metavar='NAME=VALUE', help='settings to change, e.g. engine=tfq')
    return parser


def status(args):
    found = {'packages': execute(None)['versions'], 'largest_circuit_qubits': int(math.log2(memory()[1] / 2 / (8 * COPIES)))}
    found['ready'] = [name for name, item in EXPERIMENTS.items() if set(item['packages']) <= set(found['packages'])]
    if len(found['ready']) < len(EXPERIMENTS):
        found['install'] = INSTALL
    return found


def main(argv=None):
    args = build_parser().parse_args(argv)
    options = {'tfq_python': args.tfq_python, 'seconds': args.seconds}
    try:
        if args.command in ('list', 'status'):
            print(json.dumps(describe() if args.command == 'list' else status(args), indent=2))
            return 0
        if args.command == 'replay':
            result = replay(load(Path(args.file).read_text('utf-8')), args.settings, **options)
            result['now'] = {key: value for key, value in result['now'].items() if key != 'series'}
            print(json.dumps(result, indent=2))
            return 0 if result['same'] else 1
        if args.out and Path(args.out).exists():
            raise ValueError(f'{args.out} already exists')
        given = dict(item.partition('=')[::2] for item in args.settings)
        if args.qasm:
            given['qasm'] = Path(args.qasm).read_text('utf-8')
        record = run(args.experiment, given, **options)
        shown = {key: value for key, value in record.items() if key != 'series'}
        if args.out:
            with open(args.out, 'x', encoding='utf-8', newline='\n') as file:
                json.dump(record, file, indent=2)
            shown['saved'] = args.out
        if args.remember:
            with MemoryService(args.state, args.namespace, 'simulator') as service:
                shown['note'] = service.remember(*note(record))['ref']
        print(json.dumps(shown, indent=2))
        return 1 if record['verdict'] == 'disagrees' else 0
    except KeyboardInterrupt:
        return 0
    except (ValueError, OSError, sqlite3.Error) as error:
        print(json.dumps({'error': str(error), 'type': type(error).__name__}), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
