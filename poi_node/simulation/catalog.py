"""What can be simulated: each experiment's settings, packages and limits. Imports nothing heavy."""
from __future__ import annotations
import math

INSTALL = 'python -m pip install -e ".[simulation,tensorflow]"'
SEED = (1, 0, 2**31 - 1, 'starting point of the random numbers')
QASM_LIMIT = 100_000  # characters
H2_DISTANCES = tuple(round(step / 10, 1) for step in range(1, 31)) + (0.7414,)  # in angstrom; the integrals OpenFermion ships

# settings: name: (default, lowest, highest, meaning), or (default, choices, meaning)
EXPERIMENTS = {
    'circuit': {
        'title': 'Your own OpenQASM 2.0 circuit', 'module': 'circuits', 'packages': ('cirq-core', 'qsimcirq', 'ply'),
        'settings': {'shots': (1000, 1, 100_000, 'measurements to draw'), 'noise': (0.0, 0.0, 0.5, 'depolarizing chance per qubit after each layer of gates'), 'seed': SEED},
        'limits': 'The noise is a simple model, not the noise of a particular device.'},
    'qudit': {
        'title': 'Entangled state of mixed qubits and qudits', 'module': 'circuits', 'packages': ('cirq-core',),
        'settings': {'dims': ('2,3,4', None, 'levels of each part, smallest first, e.g. 2,3,4'), 'noise': (0.01, 0.0, 1.0, 'chance that each part is replaced by random noise')},
        'limits': 'Ideal gates with noise added once at the end. Real qudit gates fail in other ways.'},
    'error-correction': {
        'title': 'Repetition code against bit flips', 'module': 'circuits', 'packages': ('cirq-core', 'qsimcirq'),
        'settings': {'distance': (5, 3, 9, 'data qubits, an odd number'), 'error': (0.1, 0.0, 0.5, 'chance that each data qubit flips'), 'shots': (10_000, 100, 100_000, 'rounds per code size'), 'seed': SEED},
        'limits': 'Corrects bit flips only, with perfect gates and readout. It is not a full quantum error-correcting code.'},
    'molecule': {
        'title': 'Energy of a hydrogen molecule', 'module': 'physics', 'packages': ('cirq-core', 'qsimcirq', 'openfermion'),
        'settings': {'distance': (0.7414, H2_DISTANCES, 'angstrom between the two atoms')},
        'limits': 'H2 in the small STO-3G basis, so the energy differs from a real molecule. No device noise.'},
    'hubbard': {
        'title': 'Electrons hopping on a lattice (Fermi-Hubbard model)', 'module': 'physics', 'packages': ('cirq-core', 'qsimcirq', 'openfermion'),
        'settings': {'columns': (2, 1, 6, 'lattice width'), 'rows': (1, 1, 6, 'lattice height'), 'hopping': (1.0, 0.0, 10.0, 'hopping strength t'), 'repulsion': (4.0, 0.0, 50.0, 'repulsion U of two electrons on one site'),
                     'time': (1.0, 0.0, 20.0, 'how long to follow the motion, in 1/t'), 'steps': (20, 1, 500, 'time steps of the circuit')},
        'limits': 'A textbook model with open edges and at most 6 sites, not a prediction for a real material.'},
    'floquet': {
        'title': 'Periodically kicked spins (discrete time crystal)', 'module': 'physics', 'packages': ('cirq-core', 'qsimcirq'),
        'settings': {'qubits': (8, 2, 16, 'spins in a row'), 'imperfection': (0.06, 0.0, 0.5, 'how far each kick falls short of a full flip'), 'coupling': (1.0, 0.0, 2.0, 'strength of the disordered coupling'),
                     'cycles': (60, 6, 500, 'kicks'), 'instances': (4, 1, 50, 'random samples of the disorder'), 'seed': SEED},
        'limits': 'A few perfect spins for a limited time. A lasting response here does not prove a phase of matter.'},
    'learn': {
        'title': 'Hybrid quantum-classical classifier trained with TensorFlow', 'module': 'learning', 'packages': ('cirq-core', 'tensorflow'),
        'settings': {'engine': ('tensorflow', ('tensorflow', 'tfq'), 'tensorflow runs everywhere; tfq is TensorFlow Quantum, which has no Windows version'), 'qubits': (4, 2, 10, 'qubits'), 'layers': (2, 1, 6, 'circuit layers'),
                     'samples': (200, 40, 2000, 'points, half of them held out'), 'steps': (80, 1, 1000, 'training steps'), 'seed': SEED},
        'limits': 'A toy data set. A simulated circuit gives no speed advantage, and matching a classical model is not a quantum advantage.'},
}


def settings_for(experiment, given=()):
    """Return complete, checked settings. `given` is a mapping or a list of "name=value" texts."""
    if experiment not in EXPERIMENTS:
        raise ValueError(f'no experiment {experiment!r}. Known: {", ".join(EXPERIMENTS)}')
    rules = EXPERIMENTS[experiment]['settings']
    if not isinstance(given, dict):
        pairs = [item.partition('=') for item in given]
        if wrong := [name for name, sign, _ in pairs if not sign]:
            raise ValueError(f'write settings as name=value, not {wrong[0]!r}')
        given = {name: value for name, _, value in pairs}
    allowed = {*rules, *(('qasm',) if experiment == 'circuit' else ())}
    if unknown := sorted(set(given) - allowed):
        raise ValueError(f'{experiment} has no setting {unknown[0]!r}. Settings: {", ".join(rules)}')
    chosen = {name: _read(name, rule, given[name]) if name in given else rule[0] for name, rule in rules.items()}
    if experiment == 'circuit':
        qasm = given.get('qasm')
        if not isinstance(qasm, str) or not 0 < len(qasm.strip()) <= QASM_LIMIT:
            raise ValueError(f'circuit needs an OpenQASM 2.0 program of at most {QASM_LIMIT} characters')
        chosen['qasm'] = qasm
    return chosen


def _read(name, rule, value):
    default = rule[0]
    try:
        value = type(default)(value)
    except (TypeError, ValueError):
        raise ValueError(f'{name} must be {"a whole number" if isinstance(default, int) else "a number"}') from None
    if len(rule) == 3:
        if rule[1] and value not in rule[1]:
            raise ValueError(f'{name} must be one of: {", ".join(map(str, sorted(rule[1])))}')
        return value
    if not (math.isfinite(value) and rule[1] <= value <= rule[2]):
        raise ValueError(f'{name} must be {rule[1]} to {rule[2]}')
    return value


def describe():
    return {name: {'title': item['title'], 'settings': {key: {'default': rule[0], 'meaning': rule[-1], **({'from': rule[1], 'to': rule[2]} if len(rule) == 4 else {'choices': list(rule[1])} if rule[1] else {})}
                                                        for key, rule in item['settings'].items()}, 'limits': item['limits']} for name, item in EXPERIMENTS.items()}
