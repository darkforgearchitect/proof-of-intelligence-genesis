import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock
from poi_node import share
from poi_node.memory_service import MemoryService
from poi_node.share import Key, Peers, ShareError, fingerprint, found, pick, receive, seal, send, unseal


class Computer:
    def __init__(self, test, root, name):
        self.name, self.key = name, Key.create(root/f'{name}.key')
        self.service = MemoryService(root/name, agent='user')
        self.peers = Peers(root/name)
        test.addCleanup(self.service.close)
        test.addCleanup(self.peers.db.close)


class ShareTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.drive = self.root/'drive'
        self.one, self.two, self.three = (Computer(self, self.root, name) for name in ('desk', 'lab', 'other'))
        self.one.peers.add('lab', self.two.key.card)
        self.two.peers.add('desk', self.one.key.card)

    def receive(self, computer=None, paths=None):
        computer = computer or self.two
        return receive(computer.service, computer.key, computer.peers, paths or found([self.drive]))

    def test_notes_and_lessons_arrive_unverified_beside_the_users_own(self):
        self.one.service.remember('database', 'We use MySQL')
        self.one.service.lesson_share('borrow twice', 'End the first borrow.', 'rust')
        self.two.service.remember('database', 'We use PostgreSQL')
        sent = send(self.one.key, self.one.peers, 'lab', pick(self.one.service, everything=True), self.drive)
        self.assertEqual(sorted(sent['subjects']), ['Lesson, Rust: borrow twice', 'database'])
        got = self.receive()
        self.assertEqual((got['saved'][0]['trust'], len(got['saved'][0]['new'])), ('unverified', 2))
        self.assertEqual(self.two.service.recall('database')['notes'][0]['text'], 'We use PostgreSQL')
        note = self.two.service.recall('From desk: database')['notes'][0]
        self.assertEqual((note['text'], note['trust']), ('We use MySQL', 'unverified'))
        self.assertEqual(self.two.service.language_guide('rust')['lessons'][0]['subject'], 'Lesson, Rust: (from desk) borrow twice')
        # What came from others is not passed on.
        with self.assertRaisesRegex(ShareError, 'nothing to share'):
            pick(self.two.service, lessons=True)

    def test_the_same_or_an_older_share_changes_nothing(self):
        self.one.service.remember('plan', 'first')
        old = send(self.one.key, self.one.peers, 'lab', pick(self.one.service, ['plan']), self.drive)
        self.one.service.remember('plan', 'second')
        send(self.one.key, self.one.peers, 'lab', pick(self.one.service, ['plan']), self.drive)
        self.assertEqual(len(self.receive()['saved']), 2)
        again = self.receive(paths=[Path(old['file'])])
        self.assertEqual((again['saved'], len(again['skipped'])), ([], 1))
        self.assertEqual(self.two.service.recall('From desk: plan')['notes'][0]['text'], 'second')

    def test_changed_foreign_and_unknown_shares_are_refused(self):
        self.one.service.remember('plan', 'secret plan')
        path = Path(send(self.one.key, self.one.peers, 'lab', pick(self.one.service, ['plan']), self.drive)['file'])
        data = path.read_bytes()
        self.assertNotIn(b'secret', data)
        document = json.loads(data)
        for name in ('once', 'box'):
            text = document[name]
            path.write_text(json.dumps({**document, name: text[:20] + ('A' if text[20] != 'A' else 'B') + text[21:]}))
            self.assertIn('changed', self.receive()['skipped'][0]['why'])
        for junk in (b'', b'[]', b'{}', b'\xff', data[:-40]):
            path.write_bytes(junk)
            self.assertEqual(len(self.receive()['skipped']), 1)
        path.write_bytes(data)
        self.assertIn('not for this computer', self.receive(self.three)['skipped'][0]['why'])
        self.two.peers.remove('desk')
        self.assertIn('not one of your peers', self.receive()['skipped'][0]['why'])

    def test_a_receiver_cannot_pass_a_share_on_as_if_it_were_for_someone_else(self):
        data = seal(self.one.key, self.two.key.card, {'number': 1, 'notes': []})
        real = share.canonical
        # The receiver re-encrypts the sender's signed text for a third computer.
        with mock.patch.object(share, 'canonical', lambda value: real({**value, 'to': self.two.key.card}) if 'to' in value else real(value)):
            forged = seal(self.one.key, self.three.key.card, {'number': 1, 'notes': []})
        self.assertEqual(unseal(self.two.key, data, [self.one.key.card])[0], self.one.key.card)
        with self.assertRaisesRegex(ShareError, 'another computer'):
            unseal(self.three.key, forged, [self.one.key.card])

    def test_bad_contents_from_a_peer(self):
        now = time.time_ns() // 1000
        for number, notes in ((2**70, []), (True and 0, []), ('1', []), (now, {}), (now, [{'subject': '', 'text': 'x'}]), (now, [{'subject': 'x', 'text': 'y' * 10001}]), (now, ['x'])):
            path = self.root/'bad.poishare'
            path.write_bytes(seal(self.one.key, self.two.key.card, {'number': number, 'notes': notes}))
            self.assertEqual(self.receive(paths=[path])['saved'], [], (number, notes))

    def test_what_is_picked(self):
        kept = self.one.service.remember('kept', 'fine')
        bad = self.one.service.remember('wrong', 'not fine')
        self.one.service.notes.review(int(bad['ref'].removeprefix('note:')), 'user', 'contested', 'it is wrong')
        self.assertEqual([note['subject'] for note in pick(self.one.service, everything=True)], ['kept'])
        self.assertTrue(kept)
        for options in ({}, {'subjects': ['wrong']}, {'subjects': ['nope']}, {'lessons': True}):
            with self.assertRaises(ShareError):
                pick(self.one.service, **options)

    def test_cards_and_names(self):
        self.assertRegex(fingerprint(self.one.key.card), r'^([0-9a-f]{4} ){5}[0-9a-f]{4}$')
        for name, card in (('lab', self.three.key.card), ('new', self.two.key.card), ('a b', self.three.key.card), ('new', 'poi-card:AAAA'), ('new', 'hello')):
            with self.assertRaises(ShareError):
                self.one.peers.add(name, card)
        with self.assertRaises(FileExistsError):
            Key.create(self.root/'desk.key')

    def test_from_the_command_line(self):
        run = lambda *arguments: share.main(['--state', str(self.root/'desk'), *arguments])
        self.one.service.remember('plan', 'x')
        with mock.patch('builtins.print') as shown, mock.patch('sys.stderr'):
            self.assertEqual(run('keygen', '--key', str(self.root/'desk'/'inside.key')), 1)
            self.assertEqual(run('send', 'lab', '--key', str(self.root/'desk.key'), '--folder', str(self.drive), '--all'), 0)
            self.assertEqual(run('peers'), 0)
        self.assertIn(fingerprint(self.two.key.card), shown.call_args[0][0])
        self.assertEqual(len(found([self.drive])), 1)


if __name__ == '__main__':
    unittest.main()
