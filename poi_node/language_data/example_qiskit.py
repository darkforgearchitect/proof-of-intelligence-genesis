from qiskit import QuantumCircuit
from qiskit.primitives import StatevectorSampler

circuit = QuantumCircuit(2)
circuit.h(0)
circuit.cx(0, 1)
circuit.measure_all()
result = StatevectorSampler(seed=7).run([circuit], shots=100).result()
print(result[0].data.meas.get_counts())
