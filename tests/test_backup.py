import contextlib
import io
import json
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock
from poi_node import backup
from poi_node.backup import BackupError, create_backup, create_backup_key, load_backup_key, restore_backup, verify_backup
from poi_node.dual_memory import DualMemory
from poi_node.forged_memory import ForgedMemoryLedger
from poi_node.governance_cli import main, open_state
from poi_node.governed_promotion import request_digest
from poi_node.learning_cycle import LearningCycle
from poi_node.memory_service import MemoryService
from poi_node.share import Peers
from test_governed_promotion import Crash, GovernedCase


class BackupCase(GovernedCase):
    def setUp(self):
        super().setUp()
        (self.root/'vault').rename(self.root/'private-artifacts')
        self.vault.root = self.root/'private-artifacts'
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.away = Path(temp.name)
        self.key = self.away/'keys'/'backup.key'
        create_backup_key(self.key)

    def backup(self):
        return create_backup(self.root, self.key, self.away/'backups')

    def restore(self, file, name='restored'):
        return restore_backup(file, self.key, self.away/name)


class RoundTripTests(BackupCase):
    def test_restores_everything_and_keeps_working(self):
        self.service.apply(*self.ready())
        pending, attestations, approval = self.ready(subject='later', name='later')
        made = self.backup()
        self.assertEqual((made['ok'], made['artifacts'], made['changes'], made['ledger']['entries']), (True, 1, 1, 1))
        self.assertEqual(made['skipped'], ['evidence.txt'])
        self.assertTrue(verify_backup(made['file'], self.key)['ok'])
        self.service.apply(pending, attestations, approval)  # used after the backup
        restored = self.restore(made['file'])
        self.assertEqual((restored['approvals_voided'], restored['active_identities']), (1, ['eval-a', 'eval-b', 'owner']))
        with open_state(self.away/'restored', 2) as service:
            self.assertEqual((service.audit()['ok'], service.ledger.verify()['entries']), (True, 1))
            self.assertEqual(service.ledger.search('claim')[0]['subject'], 'topic')
            with self.assertRaises(PermissionError):
                service.apply(pending, attestations, approval)
            fresh = service.request_promotion(service.memory.remember_short('genesis', 's', 'new', 'claim'), [self.artifact])
            self.assertEqual(fresh['evidence_sha256'], [self.artifact])

    def test_covers_every_learning_cycle_database(self):
        state = self.away/'cycle'
        with LearningCycle(state) as cycle:
            cycle.observe('genesis', 's', 'topic', 'content')
        MemoryService(state).close()
        with Peers(state):
            pass
        (state/'vectors.db').write_bytes(b'')  # derived, so neither copied nor reported
        made = create_backup(state, self.key, self.away/'backups')
        self.assertEqual(set(made['databases']), {path.name for path in state.glob('*.db')} - {'vectors.db'})
        self.assertEqual(made['skipped'], [])

    def test_backup_leaves_no_trace_and_reveals_nothing(self):
        self.service.apply(*self.ready(content='SECRETCLAIM'))
        before = sorted(path.name for path in self.root.iterdir())
        data = Path(self.backup()['file']).read_bytes()
        self.assertEqual(sorted(path.name for path in self.root.iterdir()), before)
        self.assertEqual([path.suffix for path in (self.away/'backups').iterdir()], ['.poibak'])
        for text in (b'SECRETCLAIM', b'measured result', b'forged.db', b'SQLite', self.artifact.encode()):
            self.assertNotIn(text, data)

    def test_interrupted_change_recovers_from_a_backup(self):
        request, attestations, approval = self.ready()
        with mock.patch.object(ForgedMemoryLedger, 'forge', side_effect=Crash), self.assertRaises(Crash):
            self.service.apply(request, attestations, approval)
        self.restore(self.backup()['file'])
        with open_state(self.away/'restored', 2) as service:
            self.assertEqual([item['state'] for item in service.recover()], ['committed'])
            self.assertTrue(service.audit()['ok'])

    def test_is_consistent_while_changes_are_applied(self):
        prepared = [self.ready(subject=f's{i}', name=f'a{i}') for i in range(25)]
        stop, errors = threading.Event(), []

        def work():
            try:
                with open_state(self.root, 2) as service:
                    for item in prepared:
                        service.apply(*item)
            except Exception as error:
                errors.append(error)
            finally:
                stop.set()
        worker = threading.Thread(target=work)
        worker.start()
        made = []
        while not stop.is_set() or not made:
            target = self.away/'live'/str(len(made))
            made.append(create_backup(self.root, self.key, target))
        worker.join()
        self.assertEqual(errors, [])
        for index, item in enumerate(made):
            self.restore(item['file'], f'live-{index}')
            with open_state(self.away/f'live-{index}', 2) as service:
                service.recover()
                audit = service.audit()
                self.assertTrue(item['ok'] and audit['ok'], audit)
                self.assertEqual(audit['changes'], audit['ledger']['entries'])


class DamageTests(BackupCase):
    def damaged(self, change):
        data = change(bytearray(self.data))
        (self.away/'bad.poibak').write_bytes(data)
        with self.assertRaises(BackupError):
            self.restore(self.away/'bad.poibak', 'bad')
        self.assertEqual([path.name for path in self.away.iterdir() if 'bad' in path.name], ['bad.poibak'])

    def test_any_change_to_the_file_is_refused(self):
        with mock.patch.object(backup, 'CHUNK', 1024):
            self.service.apply(*self.ready())
            self.data = Path(self.backup()['file']).read_bytes()
            header, sealed = 48, 1024 + 16
            self.assertGreater(len(self.data), header + 4 * sealed)
            for position in (0, 10, 45, header, len(self.data) // 2, len(self.data) - 1):
                def flip(data, at=position):
                    data[at] ^= 1
                    return data
                self.damaged(flip)
            first, second = slice(header, header + sealed), slice(header + sealed, header + 2 * sealed)
            self.damaged(lambda d: d[:first.start] + d[second] + d[first] + d[second.stop:])
            self.damaged(lambda d: d[:second.stop])  # cut exactly between chunks
            for change in (lambda d: d[:-1], lambda d: d + b'x', lambda d: d + d[first], lambda d: d[:header], lambda d: d[:20], lambda d: b''):
                self.damaged(change)

    def test_other_key_is_refused(self):
        made = self.backup()
        create_backup_key(self.away/'other.key')
        with self.assertRaisesRegex(BackupError, 'does not open'):
            verify_backup(made['file'], self.away/'other.key')
        (self.away/'junk.key').write_text('junk')
        with self.assertRaises(BackupError):
            load_backup_key(self.away/'junk.key')
        with self.assertRaises(FileExistsError):
            create_backup_key(self.key)

    def test_unexpected_archive_entries_are_refused(self):
        real = backup._add
        for name in ('../escape', '/tmp/escape', 'private-artifacts/../escape', 'notes.txt', 'forged.db'):
            def add(archive, member, size, source, extra=name):
                real(archive, member, size, source)
                if member == 'manifest.json':
                    real(archive, extra, 1, io.BytesIO(b'x'))
            with self.subTest(name=name), mock.patch.object(backup, '_add', add):
                made = create_backup(self.root, self.key, self.away/'odd'/name.replace('/', '_'))
                with self.assertRaisesRegex(BackupError, 'unexpected entry'):
                    self.restore(made['file'], 'odd-restored')
        self.assertFalse((self.away/'escape').exists())

    def test_altered_evidence_is_reported_but_the_rest_is_saved(self):
        self.service.apply(*self.ready())
        (self.vault.root/self.artifact).write_text('edited')
        made = self.backup()
        self.assertEqual((made['ok'], made['altered_artifacts'], len(made['failures'])), (False, [self.artifact], 1))
        self.assertFalse(self.restore(made['file'])['ok'])
        self.assertTrue((self.away/'restored'/'forged.db').is_file())


class SafetyTests(BackupCase):
    def test_never_overwrites(self):
        made = self.backup()
        (self.away/'used').mkdir()
        (self.away/'used'/'keep.txt').write_text('mine')
        for target in (self.away/'used', self.root, self.key):
            with self.assertRaises(BackupError):
                restore_backup(made['file'], self.key, target)
        self.assertEqual((self.away/'used'/'keep.txt').read_text(), 'mine')
        (self.away/'empty').mkdir()
        self.restore(made['file'], 'empty')
        with mock.patch.object(backup.time, 'time', return_value=made['created_at']), self.assertRaises(BackupError):
            self.backup()

    def test_refuses_unsafe_locations(self):
        create_backup_key(self.root/'inside.key')
        create_backup_key(self.away/'backups'/'beside.key')
        for key, target in ((self.key, self.root/'backups'), (self.root/'inside.key', self.away/'backups'), (self.away/'backups'/'beside.key', self.away/'backups')):
            with self.assertRaises(BackupError):
                create_backup(self.root, key, target)
        with self.assertRaisesRegex(BackupError, 'no PoI databases'):
            create_backup(self.away/'typo', self.key, self.away/'backups')
        self.assertFalse((self.away/'typo').exists())

    def test_failed_backup_is_cleaned_up(self):
        before = sorted(path.name for path in self.root.iterdir())
        with mock.patch.object(backup, '_audit', side_effect=OSError('disk full')), self.assertRaises(OSError):
            self.backup()
        self.assertEqual(list((self.away/'backups').iterdir()), [])
        self.assertEqual(sorted(path.name for path in self.root.iterdir()), before)

    def test_command_line(self):
        def run(*args):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                code = main(['--state', str(self.root), *map(str, args)])
            return code, json.loads(out.getvalue())
        self.assertEqual(run('backup-keygen', '--key', self.away/'cli.key')[0], 0)
        code, made = run('backup', '--key', self.away/'cli.key', '--to', self.away/'cli')
        self.assertEqual((code, made['ok']), (0, True))
        self.assertEqual(run('backup-verify', '--file', made['file'], '--key', self.away/'cli.key')[0], 0)
        self.assertEqual(run('restore', '--file', made['file'], '--key', self.away/'cli.key', '--to', self.away/'cli-state')[0], 0)
        self.assertEqual(run('restore', '--file', made['file'], '--key', self.away/'cli.key', '--to', self.away/'cli-state')[1]['type'], 'BackupError')
        self.assertEqual(run('backup-verify', '--file', made['file'], '--key', self.key)[0], 1)


if __name__ == '__main__':
    unittest.main()
