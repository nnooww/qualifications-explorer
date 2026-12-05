"""Focused issuer and temporary-database checks for NAHS fourth round."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from audit_nahs_hacking_2026_dec_agent import ISSUER, QID
from build_exam_events import create_schema
from import_nahs_hacking_2026_dec_agent import (
    checked_audit, import_event, make_event, verify_catalog,
)


class NahsHacking2026Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.audit, cls.round4 = checked_audit()
        cls.event = make_event(cls.round4)

    def test_official_grade_scope_and_exact_dates(self) -> None:
        self.assertEqual(self.event["qualification_id"], QID)
        self.assertEqual(self.event["qualification_type"], "등록민간자격")
        self.assertEqual(self.event["phase_raw"], "필기 및 실기")
        self.assertEqual(self.event["round_label"], "제4회 2급")
        self.assertEqual(
            (self.event["registration_start"], self.event["registration_end"],
             self.event["exam_start"], self.event["result_date"]),
            ("2026-12-02", "2026-12-09", "2026-12-12", "2026-12-18"),
        )
        self.assertEqual(self.round4["ongoing_grades_excluded"], ["3급", "주니어"])
        self.assertFalse(
            self.audit["pqi_acquisition_evidence"]["lifetime_unique_over_1000_proven"]
        )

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
                "managing_body TEXT,status TEXT,registration_number TEXT,"
                "accredited TEXT,grade_accredited TEXT)"
            )
            create_schema(connection)
            connection.execute(
                "INSERT INTO qualification VALUES (?,?,?,?,?,?,?)",
                (QID, "해킹보안전문가", ISSUER, "등록완료", QID[2:],
                 "등록", "N"),
            )
            verify_catalog(connection, self.event)
            import_event(connection, self.audit, self.event)
            import_event(connection, self.audit, self.event)
            self.assertEqual(connection.execute("SELECT count(*) FROM exam_event").fetchone()[0], 1)
            self.assertEqual(connection.execute("SELECT count(*) FROM source_dataset").fetchone()[0], 1)
            connection.close()


if __name__ == "__main__":
    unittest.main()
