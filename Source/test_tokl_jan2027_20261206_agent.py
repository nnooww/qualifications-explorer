"""Focused evidence and temporary-database checks for ToKL January sittings."""

from __future__ import annotations

import sqlite3
import unittest

from audit_tokl_jan2027_20261206_agent import ISSUER, QID
from build_exam_events import create_schema
from import_tokl_jan2027_20261206_agent import (
    checked_audit, import_events, make_events, verify_catalog,
)


class ToklJan2027Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.audit = checked_audit()
        cls.events = make_events(cls.audit)

    def test_issuer_schedule_receipt_and_pqi_agree(self) -> None:
        self.assertEqual([e["exam_start"] for e in self.events],
                         ["2027-01-02", "2027-01-03"])
        self.assertTrue(all(e["qualification_id"] == QID for e in self.events))
        self.assertTrue(all(e["qualification_type"] == "등록민간자격"
                            for e in self.events))
        self.assertTrue(all(e["registration_start"] == "2026-12-04"
                            and e["registration_end"] == "2026-12-31"
                            and e["result_date"] == "2027-01-08"
                            for e in self.events))
        self.assertEqual(self.events[1]["exam_start_time"], "10:00, 15:00")
        self.assertFalse(self.audit["shared_db_modified"])

    def test_temporary_import_is_idempotent(self) -> None:
        with sqlite3.connect(":memory:") as connection:
            connection.execute(
                "CREATE TABLE source_dataset(id TEXT PRIMARY KEY,title TEXT NOT NULL,"
                "provider TEXT NOT NULL,source_url TEXT NOT NULL,raw_path TEXT NOT NULL,"
                "retrieved_at_kst TEXT NOT NULL,source_modified_at TEXT,"
                "sha256 TEXT NOT NULL,raw_row_count INTEGER NOT NULL)"
            )
            connection.execute(
                "CREATE TABLE qualification(id TEXT PRIMARY KEY,name TEXT,"
                "managing_body TEXT,status TEXT,registration_number TEXT,"
                "accredited TEXT,grade_accredited TEXT)"
            )
            create_schema(connection)
            connection.execute(
                "INSERT INTO qualification VALUES (?,?,?,?,?,?,?)",
                (QID, "국어능력인증시험", ISSUER, "등록완료", QID[2:],
                 "등록", "N"),
            )
            verify_catalog(connection, self.events)
            import_events(connection, self.audit, self.events)
            import_events(connection, self.audit, self.events)
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0], 2
            )
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM source_dataset").fetchone()[0], 1
            )


if __name__ == "__main__":
    unittest.main()
