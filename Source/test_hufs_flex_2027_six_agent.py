"""Focused checks for HUFS's frozen 2027 FLEX listening/reading calendar."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from audit_hufs_flex_2027_six_agent import DEFERRED, ISSUER, QUALIFICATIONS
from build_exam_events import create_schema
from import_hufs_flex_2027_six_agent import (
    checked_audit, import_events, make_events, verify_catalog,
)


class HufsFlex2027Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.audit, cls.rounds = checked_audit()
        cls.events = make_events(cls.rounds)

    def test_six_registered_languages_and_exact_dates(self) -> None:
        self.assertEqual(len(self.events), 12)
        self.assertEqual({e["qualification_id"] for e in self.events}, set(QUALIFICATIONS))
        self.assertFalse({e["qualification_id"] for e in self.events} & set(DEFERRED))
        self.assertEqual({e["phase_raw"] for e in self.events}, {"듣기/읽기"})
        self.assertEqual({e["qualification_type"] for e in self.events}, {"국가공인민간자격"})
        self.assertEqual(
            {(e["round_label"], e["registration_start"], e["registration_end"],
              e["exam_start"], e["result_date"]) for e in self.events},
            {
                ("제1회", "2027-04-22", "2027-04-28", "2027-05-30", "2027-06-11"),
                ("제2회", "2027-09-30", "2027-10-06", "2027-11-07", "2027-11-19"),
            },
        )
        self.assertTrue(all(
            item["prior_single_grade_annual_over_1000"]["acquisitions"] > 1000
            for item in self.audit["eligible_listening_reading"]
        ))
        self.assertIsNone(
            self.audit["deferred_german_listening_reading"]["prior_single_grade_annual_over_1000"]
        )

    def test_temporary_database_import_is_idempotent(self) -> None:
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
                "managing_body TEXT,status TEXT,registration_number TEXT,accredited TEXT)"
            )
            create_schema(connection)
            connection.executemany(
                "INSERT INTO qualification VALUES (?,?,?,?,?,?)",
                [(qid, name, ISSUER, "등록완료", qid[2:], "공인")
                 for qid, (name, _, _) in QUALIFICATIONS.items()],
            )
            verify_catalog(connection)
            import_events(connection, self.audit, self.events)
            self.assertEqual(connection.execute("SELECT count(*) FROM exam_event").fetchone()[0], 12)
            self.assertEqual(connection.execute("SELECT count(*) FROM source_dataset").fetchone()[0], 1)
            import_events(connection, self.audit, self.events)
            self.assertEqual(connection.execute("SELECT count(*) FROM exam_event").fetchone()[0], 12)
            self.assertEqual(connection.execute("SELECT count(*) FROM source_dataset").fetchone()[0], 1)
            self.assertEqual(connection.execute(
                "SELECT count(*) FROM exam_event WHERE exam_start='2027-11-07' "
                "AND result_date='2027-11-19'"
            ).fetchone()[0], 6)
            connection.close()


if __name__ == "__main__":
    unittest.main()
