"""Focused, scratch-DB tests for the evidence-gated manager correction."""

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from correct_two_qualification_managers_20261206_agent import apply_corrections, verify


class ManagerCorrectionsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "scratch.sqlite3"
        with closing(sqlite3.connect(self.path)) as db:
            with db:
                db.execute("CREATE TABLE qualification (id TEXT PRIMARY KEY, name TEXT, managing_body TEXT)")
                db.executemany("INSERT INTO qualification VALUES (?,?,?)", [
                    ("NP:장례지도사", "장례지도사", "신고된 교육기관"),
                    ("NP:보육교사", "보육교사", "한국보육진흥원"),
                    ("NP:사서", "사서", "한국도서관협회"),
                ])

    def tearDown(self):
        self.temp.cleanup()

    def test_two_rows_only_and_idempotent(self):
        verify()
        self.assertEqual(apply_corrections(self.path), 2)
        self.assertEqual(apply_corrections(self.path), 0)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT id, managing_body FROM qualification ORDER BY id").fetchall(), [
                ("NP:보육교사", "한국영유아보육·교육진흥원"),
                ("NP:사서", "한국도서관협회"),
                ("NP:장례지도사", "시·도지사"),
            ])

    def test_unexpected_existing_value_aborts_transaction(self):
        with closing(sqlite3.connect(self.path)) as db:
            with db:
                db.execute("UPDATE qualification SET managing_body='unknown' WHERE id='NP:보육교사'")
        with self.assertRaises(AssertionError):
            apply_corrections(self.path)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT managing_body FROM qualification WHERE id='NP:장례지도사'").fetchone()[0], "신고된 교육기관")


if __name__ == "__main__":
    unittest.main()
