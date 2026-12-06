"""Focused scratch-DB checks for one-row childcare-director correction."""

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from correct_childcare_director_manager_20261206_agent import apply_correction, verify


class ChildcareDirectorCorrectionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "scratch.sqlite3"
        with closing(sqlite3.connect(self.db_path)) as db:
            with db:
                db.execute("CREATE TABLE qualification (id TEXT PRIMARY KEY, name TEXT, managing_body TEXT)")
                db.executemany("INSERT INTO qualification VALUES (?,?,?)", [
                    ("NP:어린이집원장", "어린이집원장", "한국보육진흥원"),
                    ("NP:보육교사", "보육교사", "한국영유아보육·교육진흥원"),
                ])

    def tearDown(self):
        self.tmp.cleanup()

    def test_one_row_only_and_idempotent(self):
        verify()
        self.assertEqual(apply_correction(self.db_path), 1)
        self.assertEqual(apply_correction(self.db_path), 0)
        with closing(sqlite3.connect(self.db_path)) as db:
            self.assertEqual(db.execute("SELECT id,managing_body FROM qualification ORDER BY id").fetchall(), [
                ("NP:보육교사", "한국영유아보육·교육진흥원"),
                ("NP:어린이집원장", "한국영유아보육·교육진흥원"),
            ])

    def test_unexpected_name_aborts(self):
        with closing(sqlite3.connect(self.db_path)) as db:
            with db:
                db.execute("UPDATE qualification SET name='wrong' WHERE id='NP:어린이집원장'")
        with self.assertRaises(AssertionError):
            apply_correction(self.db_path)


if __name__ == "__main__":
    unittest.main()
