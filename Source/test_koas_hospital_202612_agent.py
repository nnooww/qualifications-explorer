"""Focused temporary-database verification of KOAS's December online exam."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from audit_koas_hospital_202612_agent import ISSUER, NAME, QID, REG
from build_exam_events import create_schema
from import_koas_hospital_202612_agent import (
    checked_audit, import_event, make_event, verify_catalog,
)


class KoasHospital2026Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.audit, cls.schedule = checked_audit()
        cls.event = make_event(cls.schedule)

    def test_issuer_calendar_and_pqi_threshold(self) -> None:
        self.assertEqual(self.audit["pqi_prior_single_grade_annual_over_1000"],
                         {"year": 2010, "grade": "등급없음", "acquirers": 6601})
        self.assertEqual(self.event["qualification_id"], QID)
        self.assertEqual(self.event["phase"], "written")
        self.assertEqual((self.event["registration_start"], self.event["registration_end"]),
                         ("2026-12-01", "2026-12-21"))
        self.assertEqual((self.event["exam_start"], self.event["exam_end"]),
                         ("2026-12-25", "2026-12-27"))
        self.assertEqual(self.event["result_date"], "2026-12-31")
        self.assertEqual(self.event["exam_location"], "온라인")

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
                               (QID, NAME, ISSUER, "등록완료", REG, "등급없음"))
            verify_catalog(connection)
            import_event(connection, self.audit, self.event)
            import_event(connection, self.audit, self.event)
            self.assertEqual(connection.execute("SELECT count(*) FROM exam_event").fetchone()[0], 1)
            self.assertEqual(connection.execute("SELECT count(*) FROM source_dataset").fetchone()[0], 1)
            self.assertEqual(connection.execute(
                "SELECT exam_start,exam_end,result_date FROM exam_event"
            ).fetchone(), ("2026-12-25", "2026-12-27", "2026-12-31"))
            connection.close()


if __name__ == "__main__":
    unittest.main()
