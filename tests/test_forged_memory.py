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

if __name__ == '__main__':
    unittest.main()
