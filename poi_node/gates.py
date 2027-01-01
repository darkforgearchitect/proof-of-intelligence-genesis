"""Quantum gates with their exact matrices, for qubits and for levels above two. Standard library only.

The first qubit is the most significant bit of a row number, as in Cirq. Qiskit counts the other way round.
"""
from __future__ import annotations
import cmath
import math

HALF = math.sqrt(0.5)
CLOSE = 1e-9
LARGEST = 64  # rows; 6 qubits


def _controlled(matrix):
    size = len(matrix)
    return [[complex(row == column) for column in range(2 * size)] for row in range(size)] + [[0j] * size + list(row) for row in matrix]


def _diagonal(*values):
    return [[value if row == column else 0j for column in range(len(values))] for row, value in enumerate(values)]


def _turned(axis):
    def matrix(angle):
        cosine, sine = math.cos(angle / 2), math.sin(angle / 2)
        return {'x': [[cosine, -1j * sine], [-1j * sine, cosine]], 'y': [[cosine, -sine], [sine, cosine]], 'z': _diagonal(cmath.exp(-0.5j * angle), cmath.exp(0.5j * angle))}[axis]
    return matrix


def _shift(levels):
    return [[complex(row == (column + 1) % levels) for column in range(levels)] for row in range(levels)]


def _clock(levels):
    return _diagonal(*(cmath.exp(2j * math.pi * level / levels) for level in range(levels)))


X, Z, SWAP = [[0, 1], [1, 0]], _diagonal(1, -1), [[1, 0, 0, 0], [0, 0, 1, 0], [0, 1, 0, 0], [0, 0, 0, 1]]
# name: (title, parts as levels, matrix or function of an angle, OpenQASM 2.0, Cirq, use)
GATES = {
    'x': ('Pauli X (bit flip)', (2,), X, 'x q[0];', 'cirq.X', 'Flips 0 and 1.'),
    'y': ('Pauli Y', (2,), [[0, -1j], [1j, 0]], 'y q[0];', 'cirq.Y', 'Flips the bit and the phase.'),
    'z': ('Pauli Z (phase flip)', (2,), Z, 'z q[0];', 'cirq.Z', 'Changes the sign of 1.'),
    'h': ('Hadamard', (2,), [[HALF, HALF], [HALF, -HALF]], 'h q[0];', 'cirq.H', 'Turns 0 into an equal mix of 0 and 1. H X H equals Z.'),
    's': ('S, a quarter turn around Z', (2,), _diagonal(1, 1j), 's q[0];', 'cirq.S', 'Applied twice it equals Z.'),
    't': ('T, an eighth turn around Z', (2,), _diagonal(1, cmath.exp(0.25j * math.pi)), 't q[0];', 'cirq.T', 'Applied twice it equals S. With H and CNOT it can approach any circuit, and it is costly in most error-correcting codes.'),
    'sx': ('Square root of X', (2,), [[0.5 + 0.5j, 0.5 - 0.5j], [0.5 - 0.5j, 0.5 + 0.5j]], 'sdg q[0]; h q[0]; sdg q[0];', 'cirq.X**0.5', 'Applied twice it equals X. The OpenQASM form differs by a global phase, which no measurement sees.'),
    'rx': ('Turn around X by an angle', (2,), _turned('x'), 'rx({angle}) q[0];', 'cirq.rx({angle})', 'The angle is in radians.'),
    'ry': ('Turn around Y by an angle', (2,), _turned('y'), 'ry({angle}) q[0];', 'cirq.ry({angle})', 'The angle is in radians. Prepares any real mix of 0 and 1.'),
    'rz': ('Turn around Z by an angle', (2,), _turned('z'), 'rz({angle}) q[0];', 'cirq.rz({angle})', 'The angle is in radians.'),
    'cnot': ('Controlled NOT', (2, 2), _controlled(X), 'cx q[0],q[1];', 'cirq.CNOT', 'Flips the second qubit when the first is 1. After H on the first it makes a Bell pair.'),
    'cz': ('Controlled Z', (2, 2), _controlled(Z), 'cz q[0],q[1];', 'cirq.CZ', 'Changes the sign when both are 1. Both qubits play the same part.'),
    'swap': ('Swap', (2, 2), SWAP, 'swap q[0],q[1];', 'cirq.SWAP', 'Exchanges two qubits. It equals three CNOT gates.'),
    'iswap': ('iSwap', (2, 2), [[1, 0, 0, 0], [0, 0, 1j, 0], [0, 1j, 0, 0], [0, 0, 0, 1]], 's q[0]; s q[1]; h q[0]; cx q[0],q[1]; cx q[1],q[0]; h q[1];', 'cirq.ISWAP', 'Exchanges two qubits and adds a phase. Some superconducting devices have it natively.'),
    'toffoli': ('Toffoli (controlled controlled NOT)', (2, 2, 2), _controlled(_controlled(X)), 'ccx q[0],q[1],q[2];', 'cirq.CCX', 'Flips the third qubit when the first two are 1. A reversible AND.'),
    'fredkin': ('Fredkin (controlled swap)', (2, 2, 2), _controlled(SWAP), 'cx q[2],q[1]; ccx q[0],q[1],q[2]; cx q[2],q[1];', 'cirq.CSWAP', 'Exchanges the last two qubits when the first is 1. Used in the swap test, which compares two states.'),
    'qutrit-shift': ('Shift of a three-level system', (3,), _shift(3), None, None, 'Moves each level up by one, and the top level to 0. The three-level X.'),
    'qutrit-clock': ('Clock of a three-level system', (3,), _clock(3), None, None, 'Gives each level its own phase. The three-level Z.'),
}


def gate(name, angle=None):
    """One gate with its numbers, as {'title','levels','matrix','unitary',...}. Turning gates use `angle`, else pi/2."""
    title, levels, matrix, qasm, cirq, use = GATES[name]
    given = {}
    if callable(matrix):
        angle = math.pi / 2 if angle is None else angle
        matrix, given = matrix(angle), {'angle': angle}
    return {'title': title, 'use': use, 'levels': list(levels), **given, 'matrix': written(matrix), 'unitary': unitary(matrix),
            **({'qasm': qasm.format(**given), 'cirq': cirq.format(**given)} if qasm else {'note': 'OpenQASM 2.0 and the built-in gates of Cirq know only qubits; define it from this matrix.'}),
            'order': 'the first qubit is the most significant bit of a row number, as in Cirq; Qiskit counts the other way round'}


def written(matrix):
    """Each number as [real, imaginary], because JSON has no complex numbers."""
    return [[[round(complex(value).real, 12) + 0.0, round(complex(value).imag, 12) + 0.0] for value in row] for row in matrix]


def read(rows):
    """The matrix behind [[[real, imaginary], ...], ...], where a plain number is real."""
    def number(value):
        parts = value if isinstance(value, list) else [value, 0]
        if len(parts) != 2 or not all(isinstance(part, (int, float)) and not isinstance(part, bool) and math.isfinite(part) for part in parts):
            raise ValueError('a matrix holds numbers, or [real, imaginary] pairs')
        return complex(*parts)
    if not isinstance(rows, list) or not 2 <= len(rows) <= LARGEST or not all(isinstance(row, list) and len(row) == len(rows) for row in rows):
        raise ValueError(f'a gate needs a square matrix of 2 to {LARGEST} rows, as a list of rows')
    return [[number(value) for value in row] for row in rows]


def unitary(matrix):
    """Whether no state can gain or lose probability, which every gate must satisfy."""
    return all(abs(sum(complex(one).conjugate() * other for one, other in zip(column, second)) - (place == at)) < CLOSE
               for place, column in enumerate(zip(*matrix)) for at, second in enumerate(zip(*matrix)))


def product(*matrices):
    """Multiply matrices, the first written first. The last one acts first on a state."""
    result = matrices[0]
    for matrix in matrices[1:]:
        result = [[sum(one * other for one, other in zip(row, column)) for column in zip(*matrix)] for row in result]
    return result
