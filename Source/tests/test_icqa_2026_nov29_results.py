"""Verify two ICQA 1급 practical rounds and safe repeat imports."""

from __future__ import annotations

import sqlite3
import unittest

from build_exam_events import INSERT_EVENT, create_schema, empty_event
from import_icqa_2026_nov29_results import (
    SOURCE_ID, SPECS, build_events, import_events,
    official_notice_evidence, pqi_evidence, verify_catalog,
)


class IcqaNovemberResultsTests(unittest.TestCase):
    def test_official_notice_and_pqi_identity(self) -> None:
        self.assertEqual(official_notice_evidence(), {
            "registration_start": "2026-10-27",
            "registration_end": "2026-10-30",
            "exam_start": "2026-11-29", "result_date": "2026-12-08",
            "result_time": "09:00",
        })
        pqi = pqi_evidence()
        self.assertEqual(set(pqi), set(SPECS))
        self.assertEqual(pqi["P:2008-0212"]["2025_exam_grade_acquired"], 67)
        self.assertEqual(pqi["P:2008-0213"]["2025_exam_grade_acquired"], 198)
        self.assertIn("미확인", pqi["P:2008-0213"]["eligibility_note"])
        events, _ = build_events()
        self.assertEqual({event["qualification_id"] for event in events}, set(SPECS))
        self.assertEqual({event["phase"] for event in events}, {"practical"})
        self.assertEqual({event["result_date"] for event in events}, {"2026-12-08"})

    def test_existing_items_only_and_idempotent_import(self) -> None:
        with sqlite3.connect(":memory:") as connection:
            connection.executescript("""
                CREATE TABLE qualification (
                    id TEXT PRIMARY KEY, name TEXT, family TEXT,
                    managing_body TEXT, status TEXT, registration_number TEXT);
                CREATE TABLE source_dataset (
                    id TEXT PRIMARY KEY, title TEXT, provider TEXT,
                    source_url TEXT, raw_path TEXT, retrieved_at_kst TEXT,
                    source_modified_at TEXT, sha256 TEXT, raw_row_count INTEGER);
            """)
            create_schema(connection)
            connection.execute("INSERT INTO source_dataset(id) VALUES ('existing-icqa')")
            for qid, spec in SPECS.items():
                connection.execute("INSERT INTO qualification VALUES (?,?,?,?,?,?)", (
                    qid, spec["name"], "private", "(사)한국정보통신자격협회",
                    "등록완료", qid[2:],
                ))
                existing = empty_event(f"existing:{qid}", "existing-icqa", 1,
                                       spec["name"], {})
                existing.update(qualification_id=qid, phase="practical",
                                exam_start="2026-12-06", exam_end="2026-12-06")
                connection.execute(INSERT_EVENT, existing)
            events, _ = build_events()
            verify_catalog(connection, events)
            for _ in range(2):
                import_events(connection, events)
                self.assertEqual(connection.execute(
                    "SELECT COUNT(*) FROM exam_event WHERE source_id=?",
                    (SOURCE_ID,)).fetchone()[0], 2)
                self.assertEqual(connection.execute(
                    "SELECT COUNT(*) FROM exam_event").fetchone()[0], 4)
            duplicate = empty_event("duplicate", "existing-icqa", 2,
                                    SPECS["P:2008-0212"]["name"], {})
            duplicate.update(qualification_id="P:2008-0212", phase="practical",
                             exam_start="2026-11-29", exam_end="2026-11-29")
            connection.execute(INSERT_EVENT, duplicate)
            with self.assertRaisesRegex(ValueError, "already saved elsewhere"):
                verify_catalog(connection, events)


if __name__ == "__main__":
    unittest.main()
