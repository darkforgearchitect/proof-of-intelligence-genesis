"""Train circuits with TensorFlow.

`compiled` turns a Cirq circuit into ordinary TensorFlow operations with exact gradients, so it runs wherever
TensorFlow does, native Windows included. `quantum` does the same job with TensorFlow Quantum.
"""
from __future__ import annotations
import cirq
import numpy as np
import sympy
import tensorflow as tf
from .common import below, reserve


def _line(value, names):
    """Read `number * symbol + number`, which is all that `compiled` needs, as (number, position of the symbol or None, number)."""
    if not isinstance(value, sympy.Basic) or not value.free_symbols:
        return 0.0, None, float(value)
    if len(value.free_symbols) == 1:
        symbol, = value.free_symbols
        slope, rest = value.coeff(symbol), value.subs(symbol, 0)
        if not slope.free_symbols and (value - slope * symbol - rest).equals(0):
            return float(slope), names.index(symbol.name), float(rest)
    raise ValueError(f'a gate angle must be a number times one symbol plus a number, not {value}')


def compiled(circuit, names, observables):
    """Return f(values) -> expectation values. values: [batch, len(names)] float32; result: [batch, len(observables)]."""
    qubits = sorted(circuit.all_qubits())
    size = len(qubits)
    plan = []
    for op in circuit.all_operations():
        places = [qubits.index(qubit) for qubit in op.qubits]
        if not cirq.is_parameterized(op):
            plan.append((places, tf.constant(cirq.unitary(op), tf.complex64), None))
        elif isinstance(op.gate, cirq.EigenGate):
            # U(e) is a sum of fixed projectors, each turned by the angle pi * e * (its own step + the gate's shift).
            steps, parts = zip(*op.gate._eigen_components())
            angles = tf.constant([np.pi * (step + op.gate.global_shift) for step in steps], tf.float32)
            plan.append((places, tf.constant(np.array(parts), tf.complex64), (angles, *_line(op.gate.exponent, names))))
        else:
            raise ValueError(f'{op.gate} cannot be trained')
    letters = {'X': cirq.unitary(cirq.X), 'Y': cirq.unitary(cirq.Y), 'Z': cirq.unitary(cirq.Z)}
    wanted = [[(tf.constant(term.coefficient, tf.complex64), [(qubits.index(qubit), tf.constant(letters[str(pauli)], tf.complex64)) for qubit, pauli in term.items()]) for term in cirq.PauliSum.wrap(item)]
              for item in observables]

    def apply(state, places, matrix):
        front = [0, *(place + 1 for place in places)]
        order = front + [axis for axis in range(size + 1) if axis not in front]
        moved = tf.transpose(state, order)
        shape = tf.shape(moved)
        moved = tf.reshape(tf.matmul(matrix, tf.reshape(moved, [shape[0], 2**len(places), -1])), shape)
        return tf.transpose(moved, np.argsort(order))

    def expectation(values):
        batch = tf.shape(values)[0]
        state = tf.reshape(tf.one_hot(tf.zeros([batch], tf.int32), 2**size, dtype=tf.complex64), [batch] + [2] * size)
        for places, matrix, turn in plan:
            if turn:
                angles, slope, position, rest = turn
                phase = tf.expand_dims(slope * values[:, position] + rest, 1) * angles
                matrix = tf.einsum('bk,kij->bij', tf.complex(tf.cos(phase), tf.sin(phase)), matrix)
            state = apply(state, places, matrix)
        found = []
        for terms in wanted:
            total = tf.zeros([batch], tf.float32)
            for coefficient, factors in terms:
                changed = state
                for place, matrix in factors:
                    changed = apply(changed, [place], matrix)
                total += tf.math.real(coefficient * tf.reduce_sum(tf.reshape(tf.math.conj(state) * changed, [batch, -1]), axis=1))
            found.append(total)
        return tf.stack(found, axis=1)
    return expectation


def quantum(circuit, names, observables):
    """The same function, computed by TensorFlow Quantum with its adjoint gradients."""
    import tensorflow_quantum as tfq
    run = tfq.differentiators.Adjoint().generate_differentiable_op(analytic_op=tfq.get_expectation_op())
    program, wanted, symbols = tfq.convert_to_tensor([circuit]), tfq.convert_to_tensor([observables]), tf.constant(names)

    def expectation(values):
        batch = tf.shape(values)[0]
        return run(tf.repeat(program, batch), symbols, values, tf.repeat(wanted, batch, axis=0))
    return expectation


def _model(qubits, layers):
    """Each layer reads the point in again, turns every qubit by trained angles and couples neighbours."""
    row = cirq.GridQubit.rect(1, qubits)  # TensorFlow Quantum accepts grid qubits only
    inputs, weights, circuit = ['x0', 'x1'], [], cirq.Circuit()

    def weight():
        weights.append(f'w{len(weights)}')
        return sympy.Symbol(weights[-1])
    for _ in range(layers):
        circuit.append(cirq.rx(np.pi * sympy.Symbol(inputs[place % 2]))(qubit) for place, qubit in enumerate(row))
        circuit.append([cirq.ry(weight())(qubit), cirq.rz(weight())(qubit)] for qubit in row)
        circuit.append(cirq.ZZPowGate(exponent=weight())(*pair) for pair in zip(row, row[1:]))
    circuit.append(cirq.ry(weight())(qubit) for qubit in row)
    return circuit, inputs + weights, [1.0 * cirq.Z(qubit) for qubit in row]


def _train(predict, variables, points, labels, steps, rate=0.05):
    """Adam on the cross-entropy. Returns the loss of every step."""
    means, spreads = ([tf.Variable(tf.zeros_like(item)) for item in variables] for _ in range(2))

    @tf.function
    def advance(count):
        with tf.GradientTape() as tape:
            loss = tf.reduce_mean(tf.nn.sigmoid_cross_entropy_with_logits(labels, predict(points)))
        for item, slope, mean, spread in zip(variables, tape.gradient(loss, variables), means, spreads):
            mean.assign(0.9 * mean + 0.1 * slope)
            spread.assign(0.999 * spread + 0.001 * slope**2)
            item.assign_sub(rate * mean / (1 - 0.9**count) / (tf.sqrt(spread / (1 - 0.999**count)) + 1e-7))
        return loss
    return [float(advance(tf.constant(float(count)))) for count in range(1, steps + 1)]


def learn(engine, qubits, layers, samples, steps, seed):
    reserve(2**qubits * samples * layers * qubits * 4)  # TensorFlow keeps the state after every gate for the gradient
    random = np.random.default_rng(seed)
    points = random.uniform(-1, 1, (samples, 2)).astype(np.float32)
    labels = (np.hypot(*points.T) < np.sqrt(2 / np.pi)).astype(np.float32)  # inside a circle that covers half of the square
    half = samples // 2
    circuit, names, observables = _model(qubits, layers)
    expectation = (quantum if engine == 'tfq' else compiled)(circuit, names, observables)
    # Compare values and gradients with Cirq before training, at random angles.
    probe = random.uniform(-2, 2, len(names))
    place = tf.constant([probe], tf.float32)
    with tf.GradientTape() as tape:
        tape.watch(place)
        value = expectation(place)
    gradient = tape.gradient(value, place).numpy()[0]  # of the sum over the observables
    engine_cirq, row, step = cirq.Simulator(dtype=np.complex128), sorted(circuit.all_qubits()), 1e-4

    def reference(angles):
        return np.real(engine_cirq.simulate_expectation_values(circuit, observables, dict(zip(names, angles)), qubit_order=row))
    shifts = step * np.eye(len(names))
    slopes = [(reference(probe + shift).sum() - reference(probe - shift).sum()) / (2 * step) for shift in shifts]
    checks = [below('expectation values equal those of Cirq: largest difference', np.abs(value.numpy()[0] - reference(probe)).max(), 1e-4),
              below('gradients equal numerical ones from Cirq: largest difference', np.abs(gradient - slopes).max(), 1e-3)]

    def normal(*shape):
        return tf.Variable(random.normal(0, 0.5, shape).astype(np.float32))
    turns, scale, shift = normal(len(names) - 2), normal(qubits), tf.Variable(0.0)

    def hybrid(batch):
        values = tf.concat([batch, tf.repeat(turns[None], tf.shape(batch)[0], axis=0)], axis=1)
        return tf.linalg.matvec(expectation(values), scale) + shift
    size = len(names) - 2 + qubits + 1
    line, line_shift = normal(2), tf.Variable(0.0)
    hidden = -(-(size - 1) // 4)  # a small network with at least as many parameters
    first, first_shift, second, second_shift = normal(2, hidden), normal(hidden), normal(hidden), tf.Variable(0.0)
    models = {'hybrid': (hybrid, [turns, scale, shift]), 'linear': (lambda batch: tf.linalg.matvec(batch, line) + line_shift, [line, line_shift]),
              'network': (lambda batch: tf.linalg.matvec(tf.tanh(batch @ first + first_shift), second) + second_shift, [first, first_shift, second, second_shift])}
    results, series = {'parameters': {}, 'held_out_accuracy': {}, 'final_loss': {}}, {}
    for name, (predict, variables) in models.items():
        losses = _train(predict, variables, tf.constant(points[:half]), tf.constant(labels[:half]), steps)
        results['parameters'][name] = int(sum(np.prod(item.shape) for item in variables))
        results['held_out_accuracy'][name] = float(((predict(tf.constant(points[half:])).numpy() > 0) == labels[half:]).mean())
        results['final_loss'][name] = losses[-1]
        series[f'loss_{name}'] = losses
    results['most_common_label_share'] = float(max(labels[half:].mean(), 1 - labels[half:].mean()))
    return results, checks, series, ['whether the model works on real data']
