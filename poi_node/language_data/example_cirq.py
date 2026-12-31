import cirq

a, b = cirq.LineQubit.range(2)
circuit = cirq.Circuit(cirq.H(a), cirq.CNOT(a, b), cirq.measure(a, b, key='m'))
result = cirq.Simulator(seed=7).run(circuit, repetitions=100)
print(result.histogram(key='m'))
