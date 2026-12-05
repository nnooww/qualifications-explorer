"""Focused verification for the frozen CBAW coffee-barista venue calendar."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from audit_cbaw_coffee_future_20261206_agent import ISSUER, QID, REG
from build_exam_events import create_schema
from import_cbaw_coffee_future_20261206_agent import (
    checked_sessions, import_events, make_events, verify_catalog,
)


class CbawFutureCalendarTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.audit, cls.sessions = checked_sessions()
        cls.events = make_events(cls.sessions)

    def test_identity_counts_and_scope(self) -> None:
        self.assertEqual(self.audit["acquisitions_2025_total"], 1007)
        self.assertEqual(self.audit["qualification_id"], QID)
        self.assertEqual(len(self.events), 22)
        self.assertEqual(sum(e["phase"] == "written" for e in self.events), 2)
        self.assertEqual(sum(e["phase"] == "practical" for e in self.events), 20)
        self.assertEqual(min(e["exam_start"] for e in self.events), "2026-12-08")
        self.assertEqual(max(e["exam_start"] for e in self.events), "2027-01-05")
        self.assertTrue(all(e["result_date"] is None for e in self.events))
        self.assertTrue(all(e["qualification_id"] == QID for e in self.events))
        self.assertFalse(any("라떼아트" in e["exam_title"] or "핸드드립" in e["exam_title"] for e in self.events))
        hamwol = [e for e in self.events if e["exam_location"] == "함월고등학교"
                  and e["exam_start"] == "2026-12-23" and e["exam_start_time"] == "09:00"]
        self.assertEqual({e["round_label"] for e in hamwol}, {"1급", "2급"})

    def test_temporary_database_import_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            connection = sqlite3.connect(Path(tmp) / "test.sqlite3")
            connection.execute("CREATE TABLE source_dataset(id TEXT PRIMARY KEY,title TEXT NOT NULL,provider TEXT NOT NULL,source_url TEXT NOT NULL,raw_path TEXT NOT NULL,retrieved_at_kst TEXT NOT NULL,source_modified_at TEXT,sha256 TEXT NOT NULL,raw_row_count INTEGER NOT NULL)")
            connection.execute("CREATE TABLE qualification(id TEXT PRIMARY KEY, name TEXT, managing_body TEXT, status TEXT, registration_number TEXT)")
            create_schema(connection)
            connection.execute(
                "INSERT INTO qualification VALUES (?,?,?,?,?)",
                (QID, "커피바리스타", ISSUER, "등록완료", REG),
            )
            verify_catalog(connection)
            import_events(connection, self.audit, self.events)
            self.assertEqual(connection.execute("SELECT count(*) FROM exam_event").fetchone()[0], 22)
            self.assertEqual(connection.execute("SELECT count(*) FROM source_dataset").fetchone()[0], 4)
            import_events(connection, self.audit, self.events)
            self.assertEqual(connection.execute("SELECT count(*) FROM exam_event").fetchone()[0], 22)
            self.assertEqual(connection.execute("SELECT count(*) FROM source_dataset").fetchone()[0], 4)
            self.assertEqual(connection.execute(
                "SELECT count(*) FROM exam_event WHERE exam_location='진도실업고등학교' "
                "AND exam_start='2027-01-05' AND phase='practical'",
            ).fetchone()[0], 1)
            connection.close()


if __name__ == "__main__":
    unittest.main()
