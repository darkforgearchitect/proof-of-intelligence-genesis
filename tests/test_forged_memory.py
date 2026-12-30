import sqlite3
import tempfile
import unittest
from pathlib import Path
from poi_node.forged_memory import ForgedMemoryLedger

class ForgedMemoryTests(unittest.TestCase):
    def test_forge_invalidate_correct(self):
        with tempfile.TemporaryDirectory() as d:
            with ForgedMemoryLedger(Path(d)/'ledger.db') as ledger:
                original = ledger.forge('genesis','claim','incorrect value','owner')
                with self.assertRaises(sqlite3.DatabaseError):
                    ledger.db.execute('UPDATE forged_events SET claim=? WHERE id=?',('tampered',original))
                with self.assertRaises(ValueError):
                    ledger.forge('genesis','claim','replacement','owner')
                invalid = ledger.invalidate(original,'contradicted by measurement','lab-report-001','owner')
                self.assertIsNone(ledger.current('genesis','claim'))
                corrected = ledger.correct(invalid,'revised value','owner')
                self.assertEqual(ledger.current('genesis','claim')['id'],corrected)
                self.assertEqual(ledger.verify()['entries'],3)
                with self.assertRaises(sqlite3.DatabaseError):
                    ledger.db.execute('DELETE FROM forged_events WHERE id=?',(original,))

    def test_stale_changes_are_refused(self):
        with tempfile.TemporaryDirectory() as d:
            with ForgedMemoryLedger(Path(d)/'ledger.db') as ledger:
                first = ledger.forge('n','s','v1','owner')
                invalid = ledger.invalidate(first,'reason','evidence','owner')
                with self.assertRaises(ValueError):
                    ledger.invalidate(first,'again','evidence','owner')
                second = ledger.forge('n','s','v2','owner')
                ledger.invalidate(second,'reason','evidence','owner')
                with self.assertRaises(ValueError):
                    ledger.correct(invalid,'v3','owner')
                self.assertEqual(ledger.verify()['entries'],4)

    def test_state_is_checked_under_the_write_lock(self):
        for steps in ('invalidate','correct'):
            with self.subTest(steps=steps), tempfile.TemporaryDirectory() as d:
                with ForgedMemoryLedger(Path(d)/'ledger.db') as one, ForgedMemoryLedger(Path(d)/'ledger.db') as two:
                    target = one.forge('n','s','v1','owner')
                    if steps == 'correct':
                        target = one.invalidate(target,'reason','evidence','owner')
                    two.db.execute('PRAGMA busy_timeout=0')
                    append = one._append
                    def rival_first(*args):
                        with self.assertRaises(sqlite3.OperationalError):  # locked out until one commits
                            two.db.execute('BEGIN IMMEDIATE')
                        return append(*args)
                    one._append = rival_first
                    one.invalidate(target,'r','e','owner') if steps == 'invalidate' else one.correct(target,'v2','owner')
                    with self.assertRaises(ValueError):
                        two.invalidate(target,'r','e','owner') if steps == 'invalidate' else two.correct(target,'other','owner')

if __name__ == '__main__':
    unittest.main()
