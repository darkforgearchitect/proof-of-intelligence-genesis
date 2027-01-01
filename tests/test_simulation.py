"""Simulations. Tests that calculate are skipped when their packages are not installed."""
import contextlib
import importlib.util
import io
import json
import math
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from poi_node import simulate
from poi_node.conversation import converse
from poi_node.memory_service import MemoryService
from poi_node.simulation import catalog, runner

QUANTUM = all(importlib.util.find_spec(name) for name in ('cirq', 'qsimcirq', 'openfermion', 'ply'))
TENSORFLOW = all(importlib.util.find_spec(name) for name in ('cirq', 'tensorflow'))
TFQ = os.environ.get(runner.TFQ_PYTHON)
BELL = 'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[2];\ncreg c[2];\nh q[0];\ncx q[0],q[1];\nmeasure q -> c;\n'
ANSWER = {'results': {'energy': -1.0, 'counts': {'00': 5}, 'sites': [1.0, 2.0]}, 'checks': [{'check': 'x', 'got': 1.0, 'expected': 1.0, 'tolerance': 0.1, 'ok': True}],
          'series': {'loss': [0.5, 0.25]}, 'not_checked': [], 'versions': {'python': '3'}}


def program(body):
    return 'OPENQASM 2.0;\ninclude "qelib1.inc";\n' + body


class Base(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def answering(self, *answers):
        context = patch.object(runner, 'execute', side_effect=[json.loads(json.dumps(answer)) for answer in answers])
        self.addCleanup(context.stop)
        return context.start()

    def command(self, *arguments):
        """Return (exit code, printed JSON)."""
        output, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            code = simulate.main(['--state', str(self.folder/'state'), *map(str, arguments)])
        return code, json.loads(output.getvalue() or errors.getvalue())


class SettingsTests(Base):
    def test_defaults_are_valid_and_complete(self):
        for name, item in catalog.EXPERIMENTS.items():
            given = {'qasm': BELL} if name == 'circuit' else {}
            settings = catalog.settings_for(name, given)
            self.assertEqual(catalog.settings_for(name, settings), settings)
            self.assertTrue(item['limits'] and item['packages'])
        json.dumps(catalog.describe())

    def test_texts_are_read(self):
        self.assertEqual(catalog.settings_for('hubbard', ['columns=3', 'repulsion=8'])['repulsion'], 8.0)
        for wrong in (['columns=7'], ['columns=two'], ['columns=2.5'], ['colums=2'], ['columns'], ['time=nan'], ['time=inf']):
            with self.assertRaises(ValueError):
                catalog.settings_for('hubbard', wrong)
        for name, wrong in (('molecule', ['distance=0.75']), ('learn', ['engine=other']), ('circuit', []), ('circuit', {'qasm': ' '}), ('qudit', {'qasm': BELL}), ('unknown', [])):
            with self.assertRaises(ValueError):
                catalog.settings_for(name, wrong)


class RecordTests(Base):
    def test_record_is_sealed_and_repeatable(self):
        self.answering(ANSWER, ANSWER, {**ANSWER, 'results': {**ANSWER['results'], 'energy': -1.1}})
        record = runner.run('qudit')
        self.assertEqual((record['verdict'], record['evidence']), ('agrees', 'simulated'))
        text = json.dumps(record)
        self.assertEqual(runner.load(text), record)
        self.assertTrue(runner.replay(record)['same'])
        again = runner.replay(record, ['noise=0.02'])
        self.assertEqual([item['result'] for item in again['different']], ['energy'])
        self.assertEqual(again['now']['settings']['noise'], 0.02)
        for broken in (text.replace('-1.0', '-2.0'), text.replace('"agrees"', '"unchecked"'), '{}', '[]', 'no'):
            with self.assertRaises(ValueError):
                runner.load(broken)

    def test_verdicts(self):
        bad = {**ANSWER, 'checks': ANSWER['checks'] + [{'check': 'y', 'got': 1.0, 'limit': 0.0, 'ok': False}]}
        self.answering(bad, {**ANSWER, 'checks': []}, {'error': 'too large'}, {'missing': 'cirq'}, {'missing': 'tensorflow_quantum'})
        self.assertEqual(runner.run('qudit')['verdict'], 'disagrees')
        self.assertEqual(runner.run('qudit')['verdict'], 'unchecked')
        with self.assertRaisesRegex(ValueError, 'too large'):
            runner.run('qudit')
        with self.assertRaisesRegex(ValueError, 'needs cirq.*simulation'):
            runner.run('qudit')
        with self.assertRaisesRegex(ValueError, 'tfq-python'):
            runner.run('learn', ['engine=tfq'])

    def test_tfq_runs_in_its_own_python(self):
        execute = self.answering(ANSWER, ANSWER)
        runner.run('learn', ['engine=tfq'], tfq_python='other-python')
        runner.run('learn', tfq_python='other-python')
        self.assertEqual([call.args[1] for call in execute.call_args_list], ['other-python', None])

    def test_worker_errors_and_time_limit(self):
        """Real processes. The worker itself needs no extra packages."""
        self.assertIn('python', runner.execute(None)['versions'])
        with self.assertRaisesRegex(ValueError, 'stopped with code'):
            runner.execute({'experiment': 'nothing', 'settings': {}})
        with self.assertRaisesRegex(ValueError, 'did not finish'):
            runner.execute(None, seconds=0.001)

    def test_command_line(self):
        self.answering(ANSWER, ANSWER, {**ANSWER, 'checks': [{'check': 'y', 'got': 1.0, 'limit': 0.0, 'ok': False}]}, ANSWER)
        file = self.folder/'record.json'
        code, shown = self.command('run', 'qudit', 'dims=2,2', '--out', file, '--remember')
        self.assertEqual((code, shown['verdict'], 'series' in shown), (0, 'agrees', False))
        self.assertEqual(json.loads(file.read_text('utf-8'))['series'], ANSWER['series'])
        with MemoryService(self.folder/'state', 'quantum') as memory:
            kept = memory.search('Simulation qudit')['results'][0]
        self.assertEqual((kept['ref'], kept['trust']), (shown['note'], 'unverified'))
        self.assertTrue(kept['text'].startswith('SIMULATED'))
        self.assertIn(shown['sha256'], kept['text'])
        self.assertEqual(self.command('run', 'qudit', '--out', file)[0], 1)  # never replaced, and not calculated either
        self.assertEqual(self.command('replay', file)[0], 0)
        self.assertEqual(self.command('run', 'qudit')[0], 1)
        self.assertIn('hubbard', self.command('list')[1])


class ToolTests(Base):
    def service(self, **options):
        service = MemoryService(self.folder/'state', agent='tool', **options)
        self.addCleanup(service.close)
        return service

    def test_tool_is_off_unless_allowed(self):
        for service in (self.service(), self.service(simulation=True, read_only=True)):
            self.assertNotIn('simulate', {spec['name'] for spec in service.specs()})
            with self.assertRaises(KeyError):
                service.call('simulate', {})

    def test_tool_saves_what_was_calculated(self):
        service = self.service(simulation=True)
        self.answering(ANSWER, ANSWER)
        self.assertEqual(set(service.call('simulate', {})), set(catalog.EXPERIMENTS))
        result = service.call('simulate', {'experiment': 'qudit', 'settings': 'dims=2,2 noise=0'})
        self.assertEqual((result['results'], result['settings']['dims']), (ANSWER['results'], '2,2'))
        again = service.call('simulate', {'experiment': 'qudit', 'settings': 'noise=0 dims=2,2'})
        self.assertEqual(again['note'], result['note'])  # the same calculation is one note
        with self.assertRaisesRegex(ValueError, 'no setting'):
            service.call('simulate', {'experiment': 'qudit', 'settings': 'size=2'})

    def test_chat_model_can_use_it_when_allowed(self):
        class Model:
            context = 4096
            offered, replies = [], [{'tool_calls': [{'function': {'name': 'simulate', 'arguments': {'experiment': 'qudit'}}}]}, {'content': 'The simulated fidelity is 0.97.'}]

            def post(self, _, request):
                self.offered.append({tool['function']['name'] for tool in request['tools']})
                return {'message': self.replies.pop(0)}
        self.answering(ANSWER)
        model, persona = Model(), {'instructions': 'x', 'title': 'x'}
        answer = converse(self.service(simulation=True), model, 'm', persona, [], 'Simulate a qudit')
        self.assertEqual(answer['used'], [{'tool': 'simulate', 'arguments': {'experiment': 'qudit'}, 'ok': True}])
        model.replies = [{'content': 'No.'}]
        converse(self.service(), model, 'm', persona, [], 'Simulate a qudit')
        self.assertEqual(['simulate' in tools for tools in model.offered], [True, True, False])


class Calculation(Base):
    def agrees(self, experiment, settings=(), **options):
        record = runner.run(experiment, settings, **options)
        self.assertEqual(record['verdict'], 'agrees', record['checks'])
        return record


@unittest.skipUnless(QUANTUM, 'needs the simulation extra')
class QuantumTests(Calculation):
    def test_a_wrong_gate_is_noticed(self):
        from poi_node.simulation import circuits
        right = circuits.Add._unitary_
        self.assertTrue(all(item['ok'] for item in circuits.qudit('3,4', 0.1)[1]))
        with patch.object(circuits.Add, '_unitary_', lambda gate: right(gate)[:, ::-1]):
            self.assertFalse(all(item['ok'] for item in circuits.qudit('3,4', 0.1)[1]))

    def circuit(self, body, **settings):
        return runner.run('circuit', {'qasm': program(body), **settings})

    def test_bell_pair_twice(self):
        record = self.agrees('circuit', {'qasm': BELL})
        self.assertEqual(set(record['results']['counts']), {'00', '11'})
        self.assertEqual(len(record['checks']), 2)
        self.assertTrue(runner.replay(record, tolerance=0)['same'])

    def test_bits_follow_the_register(self):
        result = self.circuit('qreg q[12];creg c[12];x q[0];x q[11];measure q[0]->c[10];measure q[11]->c[2];measure q[3]->c[0];')
        self.assertEqual((result['results']['bits'], result['results']['counts']), (['c_0', 'c_2', 'c_10'], {'011': 1000}))
        self.assertEqual(result['verdict'], 'agrees')

    def test_noise_and_reset_are_compared_with_a_density_matrix(self):
        for body, noise in (('qreg q[3];h q[0];cx q[0],q[1];', 0.1), ('qreg q[2];creg c[2];h q[0];cx q[0],q[1];reset q[0];measure q->c;', 0)):
            record = self.circuit(body, noise=noise)
            self.assertEqual((record['verdict'], len(record['checks'])), ('agrees', 1))

    def test_measurements_used_by_later_gates(self):
        record = self.circuit('qreg q[2];creg c[1];creg d[1];x q[0];measure q[0]->c[0];if(c==1) x q[1];measure q[1]->d[0];')
        self.assertEqual((record['verdict'], record['results']['counts'], len(record['not_checked'])), ('unchecked', {'11': 1000}, 1))

    def test_refusals(self):
        for body, why in (('qreg q[45];h q;', 'free memory'), ('qreg q[1];nonsense q[0];', 'not a valid'), ('qreg q[1];', 'no qubits')):
            with self.assertRaisesRegex(ValueError, why):
                self.circuit(body)
        with self.assertRaisesRegex(ValueError, 'smallest first'):
            runner.run('qudit', ['dims=3,2'])
        with self.assertRaisesRegex(ValueError, 'odd'):
            runner.run('error-correction', ['distance=4'])

    def test_qudits(self):
        for dims, noise, bits in (('2,3,4', 0.1, 1), ('3,3', 0, math.log2(3))):
            self.assertAlmostEqual(self.agrees('qudit', {'dims': dims, 'noise': noise})['results']['entanglement_bits'], bits, 6)

    def test_error_correction_helps_below_one_half(self):
        rates = self.agrees('error-correction')['results']['logical_error_by_size']
        self.assertGreater(rates['1'], rates['3'])
        self.assertGreater(rates['3'], rates['5'])

    def test_molecule(self):
        results = self.agrees('molecule', ['distance=2.0'])['results']
        self.assertLess(results['circuit_energy_hartree'], results['without_correlation_hartree'] - 0.1)

    def test_hubbard(self):
        self.agrees('hubbard', ['columns=2', 'rows=2', 'steps=10'])
        # An eigenvalue of zero once came back as 4.0 from both encodings, so that they agreed on a wrong energy.
        self.assertEqual(self.agrees('hubbard', ['columns=3', 'hopping=0'])['results']['lowest_energy'], 0)

    def test_too_few_steps_are_reported(self):
        self.assertEqual(runner.run('hubbard', ['steps=1', 'time=20', 'repulsion=50'])['verdict'], 'disagrees')
        self.assertIn('halving', self.agrees('hubbard', ['steps=5'])['checks'][2]['check'])

    def test_coupling_keeps_the_kicked_spins_together(self):
        results = self.agrees('floquet', ['qubits=8', 'cycles=45'])['results']
        self.assertGreater(results['late_response_with_coupling'], 2 * abs(results['late_response_without_coupling']))


@unittest.skipUnless(TENSORFLOW, 'needs the tensorflow extra')
class LearningTests(Calculation):
    def test_learns_and_matches_cirq(self):
        record = self.agrees('learn')
        results = record['results']
        self.assertGreater(results['held_out_accuracy']['hybrid'], results['held_out_accuracy']['linear'] + 0.2)
        self.assertGreaterEqual(results['parameters']['network'], results['parameters']['hybrid'])
        self.assertLess(record['series']['loss_hybrid'][-1], record['series']['loss_hybrid'][0])

    @unittest.skipUnless(TFQ, f'needs TensorFlow Quantum, named in {runner.TFQ_PYTHON}')
    def test_tensorflow_quantum_gives_the_same_training(self):
        again = runner.replay(self.agrees('learn', ['steps=40']), ['engine=tfq'])
        self.assertEqual((again['same'], again['now']['verdict']), (True, 'agrees'), again['different'])
        self.assertIn('tensorflow-quantum', again['now']['versions'])


if __name__ == '__main__':
    unittest.main()
