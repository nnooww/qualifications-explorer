"""Check official AFPK 95th dates and duplicate-safe import."""

from __future__ import annotations

import sqlite3
import unittest

from build_exam_events import INSERT_EVENT, create_schema, empty_event
from import_ifpk_afpk_round95_result_2026 import (
    ISSUER, QUALIFICATION_ID, SOURCE_ID, build_event,
    import_event, source_evidence, verify_catalog,
)


class IfpkAfpkRound95Tests(unittest.TestCase):
    def test_original_notice_and_pqi(self) -> None:
        evidence = source_evidence()
        self.assertEqual(evidence["2025_single_grade_acquired"], 2059)
        self.assertEqual(evidence["registration_start"], "2026-10-26")
        self.assertEqual(evidence["registration_end"], "2026-11-09")
        self.assertEqual(evidence["exam_start"], "2026-11-21")
        self.assertEqual(evidence["result_date"], "2026-12-11")
        event = build_event()
        self.assertEqual(event["qualification_id"], QUALIFICATION_ID)
        self.assertEqual(event["qualification_type"], "등록민간자격")
        self.assertEqual(event["round_label"], "제95회")
        self.assertEqual(event["result_date"], "2026-12-11")
        self.assertEqual(event["exam_start_time"], "14:00")

    def test_existing_identity_idempotence_and_duplicate_rejection(self) -> None:
        with sqlite3.connect(":memory:") as connection:
            connection.executescript("""
                CREATE TABLE qualification (
                    id TEXT PRIMARY KEY, name TEXT, family TEXT,
                    managing_body TEXT, status TEXT, registration_number TEXT,
                    accredited TEXT);
                CREATE TABLE source_dataset (
                    id TEXT PRIMARY KEY, title TEXT, provider TEXT,
                    source_url TEXT, raw_path TEXT, retrieved_at_kst TEXT,
                    source_modified_at TEXT, sha256 TEXT, raw_row_count INTEGER);
            """)
            create_schema(connection)
            connection.execute("INSERT INTO qualification VALUES (?,?,?,?,?,?,?)", (
                QUALIFICATION_ID, "AFPK(재무설계사)", "private", ISSUER,
                "등록완료", "2008-0646", "등록",
            ))
            connection.execute("INSERT INTO source_dataset(id) VALUES ('existing-ifpk')")
            event = build_event()
            for _ in range(2):
                import_event(connection, event)
                self.assertEqual(connection.execute(
                    "SELECT COUNT(*) FROM exam_event WHERE source_id=?",
                    (SOURCE_ID,)).fetchone()[0], 1)
            duplicate = empty_event("duplicate", "existing-ifpk", 1,
                                    "AFPK(재무설계사)", {})
            duplicate.update(qualification_id=QUALIFICATION_ID,
                             exam_start="2026-11-21", exam_end="2026-11-21")
            connection.execute(INSERT_EVENT, duplicate)
            with self.assertRaisesRegex(ValueError, "already saved elsewhere"):
                verify_catalog(connection, event)


if __name__ == "__main__":
    unittest.main()
