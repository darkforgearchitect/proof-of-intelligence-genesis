"""Small simulated Bell-pair example, not physical quantum hardware."""
import cirq

def run(shots=100):
    q0,q1=cirq.LineQubit.range(2)
    circuit=cirq.Circuit(cirq.H(q0),cirq.CNOT(q0,q1),cirq.measure(q0,q1,key='m'))
    result=cirq.Simulator(seed=7).run(circuit,repetitions=shots)
    return {format(key,'02b'):value for key,value in result.histogram(key='m').items()}

if __name__=='__main__':
    print(run())
