"""Molecules and materials models: OpenFermion builds them, qsim runs them, exact diagonalization checks them."""
from __future__ import annotations
import math
import cirq
import numpy as np
from .common import below, check, fidelity, qsim, reserve

CHEMICAL_ACCURACY = 1.6e-3  # hartree, about 1 kcal/mol
MOST_SITES = 6


def _lowest(matrix):
    """The lowest eigenvalue. Lanczos can miss an eigenvalue of zero, so large matrices are first moved far below zero."""
    from scipy.sparse import identity
    from scipy.sparse.linalg import eigsh
    if matrix.shape[0] <= 256:
        return float(np.linalg.eigvalsh(matrix.toarray())[0])
    away = float(abs(matrix).sum(axis=1).max()) + 1  # no eigenvalue is larger
    return float(eigsh(matrix - away * identity(matrix.shape[0]), k=1, which='SA', return_eigenvectors=False)[0]) + away


def _lowest_by_electrons(matrix, sites):
    """The lowest energy for each number of electrons, from every block of fixed spin-up and spin-down electrons in full."""
    places = np.arange(4**sites)
    bits = (places[:, None] >> np.arange(2 * sites)) & 1
    up, down = bits[:, ::2].sum(axis=1), bits[:, 1::2].sum(axis=1)
    found = {}
    for one in range(sites + 1):
        for other in range(sites + 1):
            block = places[(up == one) & (down == other)]
            found.setdefault(one + other, []).append(float(np.linalg.eigvalsh(matrix[block][:, block].toarray())[0]))
    return {electrons: min(energies) for electrons, energies in found.items()}


def molecule(distance):
    import openfermion as of
    from scipy.optimize import minimize_scalar
    data = of.MolecularData([('H', (0., 0., 0.)), ('H', (0., 0., distance))], 'sto-3g', 1, description=str(distance))
    data.load()
    fermions = of.get_fermion_operator(data.get_molecular_hamiltonian())
    encoded = of.jordan_wigner(fermions)
    exact = _lowest(of.get_sparse_operator(encoded, 4))
    other = _lowest(of.get_sparse_operator(of.bravyi_kitaev(fermions), 4))
    qubits = cirq.LineQubit.range(4)
    energy_of = of.qubit_operator_to_pauli_sum(encoded, qubits)
    engine, pair = qsim(), cirq.X(qubits[0]) * cirq.X(qubits[1]) * cirq.X(qubits[2]) * cirq.Y(qubits[3])

    def energy(angle):
        """Both electrons in the lowest orbital, mixed by `angle` with both in the next one."""
        trial = cirq.Circuit(cirq.X(qubits[0]), cirq.X(qubits[1]), cirq.PauliStringPhasor(pair, exponent_neg=angle / math.pi, exponent_pos=-angle / math.pi))
        return float(np.real(engine.simulate_expectation_values(trial, [energy_of], qubit_order=qubits)[0]))
    best = minimize_scalar(energy, bounds=(-math.pi / 2, math.pi / 2), method='bounded', options={'xatol': 1e-5})
    found = float(best.fun)
    results = {'distance_angstrom': distance, 'circuit_energy_hartree': found, 'exact_energy_hartree': exact, 'without_correlation_hartree': energy(0.0)}
    checks = [check('exact energy equals the full-CI value that OpenFermion supplies', exact, data.fci_energy, 1e-6), check('two fermion encodings give the same energy', other, exact, 1e-6),
              check('circuit energy is within chemical accuracy', found, exact, CHEMICAL_ACCURACY), below('circuit energy is not below the exact one (variational principle)', exact - found, 1e-5)]
    return results, checks, {}, []


def _evolution(terms, qubits, duration, steps):
    """Second-order Trotter circuit: each term for half a step, then all again in reverse."""
    step = duration / steps
    half = [cirq.PauliStringPhasor(cirq.PauliString({qubits[place]: letter for place, letter in term}), exponent_neg=value * step / 2 / math.pi, exponent_pos=-value * step / 2 / math.pi)
            for term, value in terms if term]  # the constant only adds a global phase
    return cirq.Circuit(half + half[::-1]), steps


def hubbard(columns, rows, hopping, repulsion, time, steps):
    import openfermion as of
    from scipy.sparse.linalg import expm_multiply
    sites = columns * rows
    if not 2 <= sites <= MOST_SITES:
        raise ValueError(f'the lattice must have 2 to {MOST_SITES} sites')
    model = of.fermi_hubbard(columns, rows, hopping, repulsion, periodic=False)
    encoded, size = of.jordan_wigner(model), 2 * sites
    reserve(2**size)
    matrix = of.get_sparse_operator(encoded, size).tocsr()
    energies = _lowest_by_electrons(matrix, sites)
    filled, lowest = energies[sites], min(energies.values())
    checks = [check('another fermion encoding and another method give the same lowest energy', _lowest(of.get_sparse_operator(of.bravyi_kitaev(model), size)), lowest, 1e-6)]
    if sites == 2:
        checks.append(check('two-site energy equals the textbook formula', filled, (repulsion - math.sqrt(repulsion**2 + 16 * hopping**2)) / 2, 1e-6))
    # Motion: start with pairs of electrons on every second site.
    qubits = cirq.LineQubit.range(size)
    terms = [(term, float(np.real(value))) for term, value in encoded.terms.items()]
    full = [site for site in range(sites) if (site % columns + site // columns) % 2 == 0]
    start = np.zeros(2**size, np.complex64)
    start[sum(1 << (size - 1 - 2 * site - spin) for site in full for spin in (0, 1))] = 1
    exact = expm_multiply(-1j * time * matrix, start.astype(np.complex128))
    engine = qsim()

    def moved(count):
        once, repeats = _evolution(terms, qubits, time, count)
        return engine.simulate(once * repeats, qubit_order=qubits, initial_state=start).final_state_vector
    state = moved(steps)
    wrong, wrong_finer = 1 - fidelity(state, exact), 1 - fidelity(moved(2 * steps), exact)
    if wrong > 0.05:
        checks.append(below('circuit follows the exact motion (1 - fidelity); if not, use more steps', wrong, 0.05))
    elif wrong > 1e-4:  # halving the step must cut this error about 16 times; below, rounding hides it
        checks.append(below('halving the time step reduces the circuit error at least 8 times', wrong_finer, wrong / 8))
    else:
        checks.append(below('circuit and exact motion differ by less than rounding (1 - fidelity)', wrong, 1e-3))
    weight = np.abs(np.asarray(state, np.complex128).reshape((2,) * size))**2
    weight /= weight.sum()

    def chance(*places):
        return float(weight[tuple(1 if place in places else slice(None) for place in range(size))].sum())
    results = {'sites': sites, 'qubits': size, 'half_filled_energy': filled, 'lowest_energy': lowest, 'circuit_fidelity': 1 - wrong, 'circuit_fidelity_half_step': 1 - wrong_finer,
               'electrons_per_site': [chance(2 * site) + chance(2 * site + 1) for site in range(sites)], 'pairs_per_site': [chance(2 * site, 2 * site + 1) for site in range(sites)]}
    checks.append(check('the circuit keeps the number of electrons', sum(results['electrons_per_site']), 2 * len(full), 1e-3))
    return results, checks, {}, []


def _kicked(qubits, strength, couplings, fields, cycles, bits):
    """How far each kick leaves the spins from where they started: 1 the same, -1 flipped, averaged over the row."""
    turn = cirq.Circuit(cirq.Moment(cirq.rx(math.pi * strength)(qubit) for qubit in qubits),
                        [cirq.ZZPowGate(exponent=angle / (2 * math.pi), global_shift=-0.5)(*pair) for angle, pair in zip(couplings, zip(qubits, qubits[1:]))],
                        cirq.Moment(cirq.rz(field)(qubit) for field, qubit in zip(fields, qubits)))
    size = len(qubits)
    state = np.zeros(2**size, np.complex64)
    state[int(''.join(map(str, bits)), 2)] = 1
    engine, signs, seen = qsim(), 1 - 2 * np.asarray(bits), [1.0]
    for _ in range(cycles):
        state = engine.simulate(turn, qubit_order=qubits, initial_state=state).final_state_vector
        weight = np.abs(state.reshape((2,) * size))**2
        ones = [weight.sum(axis=tuple(other for other in range(size) if other != place))[1] / weight.sum() for place in range(size)]
        seen.append(float(np.mean(signs * (1 - 2 * np.array(ones, np.float64)))))
    return np.array(seen), turn, state


def floquet(qubits, imperfection, coupling, cycles, instances, seed):
    reserve(2**qubits)
    row, random, strength = cirq.LineQubit.range(qubits), np.random.default_rng(seed), 1 - imperfection
    with_coupling, without = np.zeros(cycles + 1), np.zeros(cycles + 1)
    for _ in range(instances):
        bits = random.integers(0, 2, qubits)
        fields, angles = random.uniform(-math.pi, math.pi, qubits), random.uniform(-1.5 * math.pi, -0.5 * math.pi, qubits - 1)
        seen, turn, last = _kicked(row, strength, coupling * angles, fields, cycles, bits)
        with_coupling += seen / instances
        without += _kicked(row, strength, 0 * angles, fields, cycles, bits)[0] / instances
    alone = _kicked(row, strength, np.zeros(qubits - 1), np.zeros(qubits), cycles, bits)[0]
    times = np.arange(cycles + 1)
    repeated = cirq.Simulator().simulate(turn * cycles, qubit_order=row, initial_state=int(''.join(map(str, bits)), 2)).final_state_vector
    checks = [below('without coupling or fields every spin follows cos(pi g t): largest difference', np.abs(alone - np.cos(math.pi * strength * times)).max(), 2e-3),
              check('Cirq and qsim reach the same final state (fidelity)', fidelity(repeated, last), 1, 1e-3)]
    late = slice(-(cycles // 3), None)
    flip = (-1.0)**times
    results = {'late_response_with_coupling': float((flip * with_coupling)[late].mean()), 'late_response_without_coupling': float((flip * without)[late].mean())}
    return results, checks, {'response_with_coupling': with_coupling.tolist(), 'response_without_coupling': without.tolist()}, []
