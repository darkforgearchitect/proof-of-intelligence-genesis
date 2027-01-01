"""Shared by the experiments: engines, a memory guard and comparisons."""
from __future__ import annotations
import math
import os
from ..hardware import memory

COPIES = 3  # the engine's state, our copy and the other engine's


def check(name, got, expected, tolerance):
    """One comparison with an independent value. NaN never passes."""
    got, expected, tolerance = float(got), float(expected), float(tolerance)
    return {'check': name, 'got': got, 'expected': expected, 'tolerance': tolerance, 'ok': abs(got - expected) <= tolerance}


def below(name, got, limit):
    got, limit = float(got), float(limit)
    return {'check': name, 'got': got, 'limit': limit, 'ok': got <= limit}


def reserve(states, density=False):
    """Refuse a simulation that would need more than half of the free memory. `states` is the size of the state vector."""
    need, free = (states**2 if density else states) * 8 * COPIES, memory()[1]
    if need > free / 2:
        raise ValueError(f'this needs about {need / 1e9:.1f} GB, more than half of the {free / 1e9:.1f} GB of free memory. Use fewer qubits or levels')


def qsim(seed=None):
    import qsimcirq
    return qsimcirq.QSimSimulator(qsimcirq.QSimOptions(cpu_threads=os.cpu_count() or 1), seed=seed)


def fidelity(one, other):
    import numpy as np
    one, other = (np.asarray(state, np.complex128).ravel() for state in (one, other))
    return abs(np.vdot(one, other))**2 / (np.vdot(one, one).real * np.vdot(other, other).real)


def sampling_error(probabilities, shots):
    """The distance between drawn and exact frequencies that chance exceeds less than once in a million runs (McDiarmid's inequality)."""
    import numpy as np
    return float(np.sqrt(probabilities * (1 - probabilities) / shots).sum() / 2) + math.sqrt(math.log(1e6) / (2 * shots))
