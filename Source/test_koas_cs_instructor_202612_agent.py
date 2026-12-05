"""Focused tests for KOAS CS-instructor grade-specific December exams."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from audit_koas_cs_instructor_202612_agent import ISSUER, NAME, QID, REG
from build_exam_events import create_schema
from import_koas_cs_instructor_202612_agent import (
    checked_audit, import_events, make_events, verify_catalog,
)


class KoasCsInstructor2026Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.audit, cls.calendar = checked_audit()
        cls.events = make_events(cls.calendar)

    def test_both_grades_and_threshold(self) -> None:
        self.assertEqual(self.audit["pqi_prior_single_grade_annual_over_1000"],
                         {"year": 2016, "grade": "2급", "acquirers": 1716})
        self.assertEqual(len(self.events), 2)
        self.assertEqual({e["round_label"] for e in self.events},
                         {"제104회 1급 (2026년 12차)", "제104회 2급 (2026년 12차)"})
        self.assertEqual({e["qualification_id"] for e in self.events}, {QID})
        self.assertEqual({(e["exam_start"], e["exam_end"], e["result_date"])
                          for e in self.events}, {("2026-12-25", "2026-12-27", "2026-12-31")})
        self.assertEqual({e["phase"] for e in self.events}, {"written"})

    def test_temporary_import_twice_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            connection = sqlite3.connect(Path(tmp) / "test.sqlite3")
            connection.execute(
                "CREATE TABLE source_dataset(id TEXT PRIMARY KEY,title TEXT NOT NULL,"
                "provider TEXT NOT NULL,source_url TEXT NOT NULL,raw_path TEXT NOT NULL,"
                "retrieved_at_kst TEXT NOT NULL,source_modified_at TEXT,"
                "sha256 TEXT NOT NULL,raw_row_count INTEGER NOT NULL)"
            )
            connection.execute(
                "CREATE TABLE qualification(id TEXT PRIMARY KEY,name TEXT,"
                "managing_body TEXT,status TEXT,registration_number TEXT,grade TEXT)"
            )
            create_schema(connection)
            connection.execute("INSERT INTO qualification VALUES (?,?,?,?,?,?)",
                               (QID, NAME, ISSUER, "등록완료", REG, "1급,2급"))
            verify_catalog(connection)
            import_events(connection, self.audit, self.events)
            import_events(connection, self.audit, self.events)
            self.assertEqual(connection.execute("SELECT count(*) FROM exam_event").fetchone()[0], 2)
            self.assertEqual(connection.execute("SELECT count(*) FROM source_dataset").fetchone()[0], 1)
            connection.close()


if __name__ == "__main__":
    unittest.main()
