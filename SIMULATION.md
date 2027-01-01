# Simulation

Calculate quantum circuits, a molecule, a materials model, driven spins and hybrid quantum-classical learning on this computer. Every result is compared with something independent, such as a formula, a second engine or an exact calculation, and says so.

**These are simulations, not measurements on a device.** A passed check means the calculation is right, not that hardware would behave the same.

## Install

```powershell
python -m pip install -e ".[simulation,tensorflow]"
python -m poi_node.simulate status
```

Native Windows, Linux and macOS; Python 3.12 or later is recommended. TensorFlow alone is a download of about 375 MB on Windows and only `learn` needs it, so leave out `,tensorflow` to save space. `status` shows what is installed and the largest circuit that fits in free memory.

| Library | Used for |
|---|---|
| Cirq | Builds every circuit, runs qudits and noise, and is the second engine |
| qsim (`qsimcirq`) | Google's fast simulator; the main engine |
| OpenFermion | The molecule and the Fermi-Hubbard model |
| TensorFlow | Trains circuits; PoI compiles a Cirq circuit into TensorFlow operations with exact gradients |
| TensorFlow Quantum | A second engine for training, where it exists ([below](#tensorflow-quantum)) |

## Run

```powershell
python -m poi_node.simulate list
python -m poi_node.simulate run hubbard columns=3 repulsion=8 --out hubbard.json --remember
python -m poi_node.simulate run circuit noise=0.01 --qasm polyglot\quantum\bell.qasm
python -m poi_node.simulate replay hubbard.json
```

| Experiment | What it does | Checked against |
|---|---|---|
| `circuit` | Runs your OpenQASM 2.0 program, with noise if you like | The other engine up to 20 qubits; exact probabilities, or a density matrix up to 10 noisy qubits |
| `qudit` | Entangles qubits with qudits of 3 or more levels | The state written by hand; formulas for entanglement and for fidelity under noise |
| `error-correction` | Repetition code: does more redundancy lower the error? | The binomial formula |
| `molecule` | Energy of H2 from a variational circuit | The full-CI energy; a second encoding of the electrons |
| `hubbard` | Ground energy and motion of electrons on up to 6 sites | The two-site formula; a second encoding and method; exact time evolution |
| `floquet` | Kicked spins that answer at half the driving rate (discrete time crystal) | The formula for uncoupled spins; the other engine |
| `learn` | Trains a hybrid classifier next to two classical ones | Values and gradients from Cirq |

The verdict is `agrees`, `disagrees` (do not rely on it; the exit code is 1) or `unchecked`, and `not_checked` lists what could not be compared. `--out` saves the whole record with its settings, versions, curves and a SHA-256. The hash finds later changes but does not say who made the file. `--remember` saves a note marked `SIMULATED`, which stays unverified until you review it. `replay` repeats a record and lists every result that moved.

Each run has its own process, so its memory is returned at once. A run is refused if it needs more than half of the free memory, and stopped after 10 minutes unless you change `--seconds`. Each extra qubit doubles memory and time. On a 4-core Linux machine the defaults took 2 to 7 seconds.

## Let an AI tool use it

Simulations are off for tools until you allow them:

```powershell
python -m poi_node.memory_cli --state private-poi-state --namespace quantum serve --allow-simulation
python -m poi_node.memory_cli --state private-poi-state --namespace quantum chat --chat-model gemma4:e2b --persona quantum-researcher --allow-simulation
```

The tool can choose an experiment, settings and an OpenQASM text, nothing else: no Python code and no files. PoI, not the model, writes the numbers into memory. A tool's run is stopped after 2 minutes. Use with a real local model has not been tried yet.

## TensorFlow Quantum

TensorFlow Quantum 0.7.6 has **no Windows version**, and it needs an older Cirq than OpenFermion does, so it cannot share an environment with the rest. On Windows use the default `engine=tensorflow`, which does the same calculation: trained from the same start, both engines ended with the same held-out accuracy and a loss within 0.00001.

To use it on Linux or macOS with Python 3.11 or 3.12:

```bash
python3.12 -m venv ~/tfq
~/tfq/bin/python -m pip install -e ".[tfq]"
python -m poi_node.simulate --tfq-python ~/tfq/bin/python run learn engine=tfq
```

To compare both engines on one record, run `learn --out learn.json`, then `replay learn.json engine=tfq` with the same `--tfq-python`.

## Limits

- Small systems only. An exact state vector needs 8 bytes times 2 to the number of qubits, several times over.
- Nothing here shows a quantum advantage. In `learn`, the circuit's own structure suits the toy data, so beating the small network there says nothing about other data.
- Noise is a simple model, not that of a particular device. No claim about room-temperature hardware or a real material can be drawn from these results.
- TensorFlow 2.22 does not start with NumPy 2.6, so the install keeps NumPy below it.
- "D-Sim" was read as Google's qsim. No quantum package of that name was found on PyPI or in a web search.
