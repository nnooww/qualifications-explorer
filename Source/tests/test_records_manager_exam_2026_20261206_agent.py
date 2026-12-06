"""Focused checks for the official 2026 records manager exam import."""

import sqlite3
import unittest

from build_exam_events import INSERT_EVENT, create_schema, empty_event
from import_records_manager_exam_2026_20261206_agent import (
    DATES, QUALIFICATION_ID, SOURCE_ID, build_event, cumulative_acquirers,
    import_event, schedule_from_official_sources,
)


def memory_catalog():
    connection = sqlite3.connect(":memory:")
    connection.execute("PRAGMA foreign_keys=ON")
    connection.executescript("""
        CREATE TABLE qualification (
            id TEXT PRIMARY KEY, family TEXT, name TEXT, managing_body TEXT
        );
        CREATE TABLE source_dataset (
            id TEXT PRIMARY KEY, title TEXT, provider TEXT,
            source_url TEXT, raw_path TEXT, retrieved_at_kst TEXT,
            source_modified_at TEXT, sha256 TEXT, raw_row_count INTEGER
        );
    """)
    connection.executemany(
        "INSERT INTO qualification VALUES (?,?,?,?)",
        [(QUALIFICATION_ID, "national_professional", "기록물관리전문요원", "국가기록원"),
         ("NP:다른자격", "national_professional", "다른자격", "다른기관")],
    )
    create_schema(connection)
    connection.execute("INSERT INTO source_dataset (id) VALUES ('unrelated')")
    other = empty_event("unrelated:1", "unrelated", 1, "다른자격", {})
    other.update(qualification_id="NP:다른자격", exam_start="2027-01-01")
    connection.execute(INSERT_EVENT, other)
    return connection


class RecordsManagerExam2026Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schedule = schedule_from_official_sources()
        cls.event = build_event(cls.schedule)

    def test_official_registration_exam_result_and_holder_threshold(self):
        self.assertEqual({key: self.schedule[key] for key in DATES}, DATES)
        self.assertEqual(self.schedule["exam_start_time"], "13:00")
        self.assertEqual(cumulative_acquirers(), 2383)
        self.assertEqual(self.event["phase"], "written")
        self.assertEqual(self.event["qualification_id"], QUALIFICATION_ID)
        self.assertLess(self.event["exam_start"], "2026-12-06")

    def test_idempotent_import_preserves_unrelated_event(self):
        with memory_catalog() as connection:
            original = connection.execute(
                "SELECT * FROM exam_event WHERE id='unrelated:1'"
            ).fetchone()
            first = import_event(connection, self.event)
            self.assertEqual((first["before"], first["after"]), (1, 2))
            stored = connection.execute(
                "SELECT registration_start,registration_end,exam_start,result_date "
                "FROM exam_event WHERE source_id=?", (SOURCE_ID,)
            ).fetchone()
            self.assertEqual(stored, ("2026-03-04", "2026-03-06", "2026-04-25", "2026-06-05"))
            second = import_event(connection, self.event)
            self.assertEqual((second["before"], second["after"], second["replaced"]), (2, 2, 1))
            self.assertEqual(connection.execute(
                "SELECT * FROM exam_event WHERE id='unrelated:1'"
            ).fetchone(), original)
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_duplicate_official_date_from_other_source_is_rejected(self):
        with memory_catalog() as connection:
            duplicate = empty_event("unrelated:records", "unrelated", 2, "기록물관리전문요원", {})
            duplicate.update(qualification_id=QUALIFICATION_ID, exam_start="2026-04-25")
            connection.execute(INSERT_EVENT, duplicate)
            with self.assertRaisesRegex(ValueError, "Another source"):
                import_event(connection, self.event)
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,)
            ).fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
