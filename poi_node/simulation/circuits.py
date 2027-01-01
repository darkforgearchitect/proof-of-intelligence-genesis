"""Circuits on Cirq and qsim: your own OpenQASM program, mixed qudits, and a repetition code."""
from __future__ import annotations
import itertools
import math
import re
import cirq
import numpy as np
from .common import below, check, fidelity, qsim, reserve, sampling_error

EXACT_NOISE = 10  # qubits up to which noise is also computed exactly, as a density matrix
EXACT_STATE = 20  # qubits up to which the second engine repeats the calculation
SHOWN = 16


def circuit(qasm, shots, noise, seed):
    from cirq.contrib.qasm_import import circuit_from_qasm
    from cirq.contrib.qasm_import.exception import QasmException
    try:
        program = circuit_from_qasm(qasm)
    except (QasmException, RecursionError) as error:
        raise ValueError(f'this is not a valid OpenQASM 2.0 program: {error or type(error).__name__}') from None
    qubits = sorted(program.all_qubits())
    if not qubits:
        raise ValueError('the program uses no qubits')
    reserve(2**len(qubits))
    measures = [op for op in program.all_operations() if cirq.is_measurement(op)]
    gates = cirq.Circuit(op for op in program.all_operations() if not cirq.is_measurement(op))
    at_end = program.are_all_measurements_terminal() and not any(cirq.control_keys(op) for op in program.all_operations())
    if not measures:
        measures = [cirq.measure(*qubits, key='all')]
    if noise:
        gates = gates.with_noise(cirq.depolarize(noise))
        program = program.with_noise(cirq.depolarize(noise))
    sampled = gates + cirq.Moment(measures) if at_end else program
    keys = sorted({cirq.measurement_key_name(op) for op in measures}, key=lambda key: [int(part) if part.isdecimal() else part for part in re.split(r'(\d+)', key)])
    measures.sort(key=lambda op: keys.index(cirq.measurement_key_name(op)))  # so that bits read in register order
    # qsim has no gates that depend on an earlier measurement.
    drawn = (qsim(seed) if at_end else cirq.Simulator(seed=seed)).run(sampled, repetitions=shots)
    rows = np.concatenate([drawn.records[key].reshape(shots, -1) for key in keys], axis=1)
    outcomes, counts = np.unique(rows, axis=0, return_counts=True)
    order = np.argsort(-counts, kind='stable')[:SHOWN]
    results = {'qubits': len(qubits), 'layers': len(program), 'outcomes_seen': len(counts), 'bits': keys, 'counts': {''.join(map(str, outcomes[index])): int(counts[index]) for index in order}}
    checks, missing = [], []
    exact, by_chance = None, not cirq.has_unitary(gates)  # noise, or a reset
    if not at_end:
        missing.append('the exact result, because the program uses a measurement before its end')
    elif by_chance and len(qubits) <= EXACT_NOISE:
        reserve(2**len(qubits), density=True)
        exact = np.diag(cirq.DensityMatrixSimulator().simulate(gates, qubit_order=qubits).final_density_matrix).real
    elif by_chance:
        missing.append(f'the exact effect of noise or resets, which is computed only up to {EXACT_NOISE} qubits')
    elif len(qubits) <= EXACT_STATE:
        fast = qsim().simulate(gates, qubit_order=qubits).final_state_vector
        slow = cirq.Simulator().simulate(gates, qubit_order=qubits).final_state_vector
        checks.append(check('Cirq and qsim reach the same state (fidelity)', fidelity(fast, slow), 1, 1e-4))
        exact = np.abs(slow)**2
    else:
        missing.append(f'the second engine, which is used only up to {EXACT_STATE} qubits')
    if exact is not None:
        places = [qubits.index(qubit) for op in measures for qubit in op.qubits]
        others = tuple(set(range(len(qubits))) - set(places))
        kept = sorted(places)
        table = exact.reshape((2,) * len(qubits)).sum(axis=others).transpose([kept.index(place) for place in places])
        table = np.asarray(table, np.float64) / table.sum()
        found = np.zeros_like(table)
        found[tuple(outcomes.T)] = counts / shots
        limit = sampling_error(table, shots)
        if limit < 0.5:
            checks.append(below('distance of the drawn outcomes from the exact probabilities', np.abs(found - table).sum() / 2, limit))
        else:
            missing.append('drawn against exact probabilities: too few shots for so many possible outcomes')
    return results, checks, {}, missing


class Fourier(cirq.Gate):
    """Turns level 0 into an equal mix of all levels: the Hadamard gate of a qudit."""

    def __init__(self, levels):
        self.levels = levels

    def _qid_shape_(self):
        return (self.levels,)

    def _unitary_(self):
        steps = np.arange(self.levels)
        return np.exp(2j * np.pi * np.outer(steps, steps) / self.levels) / math.sqrt(self.levels)


class Add(cirq.Gate):
    """|a, b> becomes |a, a + b>: the CNOT gate of two qudits, which may have different numbers of levels."""

    def __init__(self, first, second):
        self.first, self.second = first, second

    def _qid_shape_(self):
        return (self.first, self.second)

    def _unitary_(self):
        size = self.first * self.second
        matrix = np.zeros((size, size))
        for a, b in itertools.product(range(self.first), range(self.second)):
            matrix[a * self.second + (a + b) % self.second, a * self.second + b] = 1
        return matrix


class Randomize(cirq.Gate):
    """With probability `chance`, replace a qudit by the completely mixed state."""

    def __init__(self, levels, chance):
        self.levels, self.chance = levels, chance

    def _qid_shape_(self):
        return (self.levels,)

    def _mixture_(self):
        shift, turn = np.roll(np.eye(self.levels), 1, axis=0), np.diag(np.exp(2j * np.pi * np.arange(self.levels) / self.levels))
        share = self.chance / self.levels**2
        return tuple((share + (1 - self.chance if a == b == 0 else 0), np.linalg.matrix_power(shift, a) @ np.linalg.matrix_power(turn, b)) for a, b in itertools.product(range(self.levels), repeat=2))


def qudit(dims, noise):
    try:
        levels = [int(part) for part in dims.split(',')]
    except ValueError:
        raise ValueError('dims must look like 2,3,4') from None
    if not 2 <= len(levels) <= 10 or not all(2 <= level <= 16 for level in levels) or levels[0] != min(levels):
        raise ValueError('dims needs 2 to 10 parts of 2 to 16 levels each, with the smallest first')
    size = math.prod(levels)
    reserve(size, density=True)
    parts = [cirq.LineQid(index, level) for index, level in enumerate(levels)]
    gates = cirq.Circuit(Fourier(levels[0])(parts[0]), (Add(levels[0], level)(parts[0], part) for part, level in zip(parts[1:], levels[1:])))
    state = cirq.Simulator(dtype=np.complex128).simulate(gates, qubit_order=parts).final_state_vector
    wanted = np.zeros(levels)
    for level in range(levels[0]):
        wanted[(level,) * len(levels)] = 1 / math.sqrt(levels[0])
    weights = np.linalg.svd(state.reshape(levels[0], -1), compute_uv=False)**2
    weights = weights[weights > 1e-12]
    entropy = float(-(weights * np.log2(weights)).sum())
    noisy = gates + cirq.Moment(Randomize(level, noise)(part) for part, level in zip(parts, levels))
    mixed = cirq.DensityMatrixSimulator(dtype=np.complex128).simulate(noisy, qubit_order=parts).final_density_matrix
    reached = float(np.vdot(state, mixed @ state).real)
    # By hand: average over every set of parts that the noise can hit. What is left of the state stays diagonal.
    expected = 0.0
    for hit in itertools.product((False, True), repeat=len(levels)):
        lost = math.prod(level for level, struck in zip(levels, hit) if struck)
        overlap = 1 if not any(hit) else 1 / lost if all(hit) else 1 / (levels[0] * lost)
        expected += math.prod(noise if struck else 1 - noise for struck in hit) * overlap
    results = {'levels': levels, 'state_size': size, 'entanglement_bits': entropy, 'fidelity': reached}
    return results, [check('the circuit builds |00..> + |11..> + ... (fidelity)', fidelity(state, wanted), 1, 1e-6), check('entanglement equals log2 of the smallest part', entropy, math.log2(levels[0]), 1e-6), check('fidelity equals the formula for this noise', reached, expected, 1e-6)], {}, []


def _correction(syndrome):
    """The smaller of the two sets of flips that explain which neighbours disagree."""
    flips = np.concatenate([np.zeros((len(syndrome), 1), int), np.cumsum(syndrome, axis=1) % 2], axis=1)
    return np.where(flips.sum(axis=1, keepdims=True) * 2 > flips.shape[1], 1 - flips, flips)


def error_correction(distance, error, shots, seed):
    if distance % 2 == 0:
        raise ValueError('distance must be odd, so that a majority exists')
    reserve(2**(2 * distance - 1))
    checks, sizes = [], list(range(3, distance + 1, 2))
    rates = {'1': error}
    for size in sizes:
        data, helpers = cirq.LineQubit.range(size), cirq.LineQubit.range(size, 2 * size - 1)
        program = cirq.Circuit(
            cirq.X(data[0]), (cirq.CNOT(data[0], qubit) for qubit in data[1:]),  # logical 1
            cirq.Moment(cirq.bit_flip(error)(qubit) for qubit in data),
            ((cirq.CNOT(data[index], helper), cirq.CNOT(data[index + 1], helper)) for index, helper in enumerate(helpers)),
            cirq.measure(*helpers, key='syndrome'), cirq.measure(*data, key='data'))
        drawn = qsim(seed + size).run(program, repetitions=shots).measurements
        repaired = drawn['data'] ^ _correction(drawn['syndrome'])
        rate = float((repaired[:, 0] == 0).mean())
        expected = sum(math.comb(size, flips) * error**flips * (1 - error)**(size - flips) for flips in range(size // 2 + 1, size + 1))
        rates[str(size)] = rate
        # Five standard errors, and never less than five events, because rare events do not follow a bell curve.
        checks.append(check(f'logical error of {size} qubits equals the binomial formula', rate, expected, 5 * max(math.sqrt(expected * (1 - expected) / shots), 1 / shots)))
    return {'logical_error_by_size': rates}, checks, {}, []
