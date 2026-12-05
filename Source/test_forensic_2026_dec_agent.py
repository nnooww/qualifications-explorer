"""Verify frozen forensics stages and idempotent import in a temporary DB."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from audit_forensic_2026_dec_agent import ISSUER, QID
from build_exam_events import create_schema
from import_forensic_2026_dec_agent import (
    checked_audit, import_events, make_events, verify_catalog,
)


class Forensic2026Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.audit, cls.rows = checked_audit()
        cls.events = make_events(cls.rows)

    def test_official_stages_and_pending_result(self) -> None:
        self.assertEqual(len(self.events), 4)
        self.assertEqual({e["qualification_id"] for e in self.events}, {QID})
        self.assertEqual({e["qualification_type"] for e in self.events}, {"공인민간자격"})
        self.assertEqual(
            [(e["round_label"], e["phase"], e["exam_start"],
              e["result_date"], e["result_date_end"])
             for e in self.events],
            [
                ("제26회 2급", "written", "2026-04-18", "2026-04-24", "2026-05-01"),
                ("제26회 2급", "practical", "2026-06-13", "2026-07-17", "2026-07-24"),
                ("제27회 2급", "written", "2026-09-12", "2026-09-18", "2026-09-25"),
                ("제27회 2급", "practical", "2026-11-21", "2026-12-11", "2026-12-18"),
            ],
        )
        self.assertEqual(
            self.audit["pqi_acquisition_evidence"]["single_grade_annual_max"]["acquisitions"],
            408,
        )
        self.assertFalse(self.audit["pqi_acquisition_evidence"]["lifetime_unique_over_1000_proven"])

    def test_temporary_import_is_idempotent(self) -> None:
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
                "managing_body TEXT,status TEXT,registration_number TEXT,"
                "accredited TEXT,grade_accredited TEXT)"
            )
            create_schema(connection)
            connection.execute(
                "INSERT INTO qualification VALUES (?,?,?,?,?,?,?)",
                (QID, "디지털포렌식전문가", ISSUER, "등록완료", QID[2:],
                 "부분공인", "1급(N),2급(Y)"),
            )
            verify_catalog(connection, self.events)
            import_events(connection, self.audit, self.events)
            import_events(connection, self.audit, self.events)
            self.assertEqual(connection.execute("SELECT count(*) FROM exam_event").fetchone()[0], 4)
            self.assertEqual(connection.execute("SELECT count(*) FROM source_dataset").fetchone()[0], 1)
            connection.close()


if __name__ == "__main__":
    unittest.main()
