"""Checks that the archived architect notice imports without affecting other exams."""

import sqlite3
import unittest

from build_exam_events import INSERT_EVENT, create_schema, empty_event
from import_architect_exam_2027 import (
    DATES, QUALIFICATION_ID, SOURCE_ID, import_event, validate_notice,
)


class ArchitectExam2027Tests(unittest.TestCase):
    def test_official_pdf_dates_and_idempotent_import(self):
        self.assertEqual(validate_notice(), DATES)
        with sqlite3.connect(":memory:") as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            connection.executescript(
                """CREATE TABLE qualification (
                    id TEXT PRIMARY KEY, family TEXT, name TEXT
                );
                CREATE TABLE source_dataset (
                    id TEXT PRIMARY KEY, title TEXT, provider TEXT,
                    source_url TEXT, raw_path TEXT, retrieved_at_kst TEXT,
                    source_modified_at TEXT, sha256 TEXT, raw_row_count INTEGER
                );"""
            )
            connection.executemany(
                "INSERT INTO qualification (id, family, name) VALUES (?, ?, ?)",
                [(QUALIFICATION_ID, "national_professional", "건축사"),
                 ("NP:다른자격", "national_professional", "다른자격")],
            )
            create_schema(connection)
            connection.execute("INSERT INTO source_dataset (id) VALUES ('unrelated')")
            unrelated = empty_event("unrelated:1", "unrelated", 1, "다른자격", {})
            unrelated.update(qualification_id="NP:다른자격", exam_start="2027-05-01")
            connection.execute(INSERT_EVENT, unrelated)
            original = connection.execute(
                "SELECT * FROM exam_event WHERE id='unrelated:1'"
            ).fetchone()

            first = import_event(connection, DATES)
            self.assertEqual(first["events_before"], 1)
            self.assertEqual(first["events_after"], 2)
            stored = connection.execute(
                """SELECT registration_start, registration_end, exam_start,
                          exam_end, result_date, source_record_url
                   FROM exam_event WHERE source_id=?""", (SOURCE_ID,)
            ).fetchone()
            self.assertEqual(stored[:5], (
                "2027-01-06", "2027-01-13", "2027-03-06",
                "2027-03-06", "2027-06-09",
            ))
            self.assertIn("kira.or.kr", stored[5])

            second = import_event(connection, DATES)
            self.assertEqual(second["events_before"], 2)
            self.assertEqual(second["events_after"], 2)
            self.assertEqual(second["replaced_source_events"], 1)
            self.assertEqual(connection.execute(
                "SELECT * FROM exam_event WHERE id='unrelated:1'"
            ).fetchone(), original)
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,)
            ).fetchone()[0], 1)
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])


if __name__ == "__main__":
    unittest.main()
