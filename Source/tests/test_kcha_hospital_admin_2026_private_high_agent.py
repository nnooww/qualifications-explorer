"""Independent memory-DB checks for the 2026 hospital administrator record."""

import sqlite3
import unittest
from contextlib import closing

from build_exam_events import INSERT_EVENT, create_schema, empty_event
from import_kcha_hospital_admin_2026_private_high_agent import (
    EVENT_ID, QID, SOURCE_ID, build_event, import_event, verify_official_sources,
)


def memory_catalog() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.execute("PRAGMA foreign_keys=ON")
    connection.executescript("""
        CREATE TABLE qualification (
            id TEXT PRIMARY KEY, name TEXT, family TEXT, managing_body TEXT,
            status TEXT, grade TEXT, registration_number TEXT
        );
        CREATE TABLE source_dataset (
            id TEXT PRIMARY KEY, title TEXT, provider TEXT,
            source_url TEXT, raw_path TEXT, retrieved_at_kst TEXT,
            source_modified_at TEXT, sha256 TEXT, raw_row_count INTEGER
        );
    """)
    connection.execute(
        "INSERT INTO qualification VALUES (?,?,?,?,?,?,?)",
        (QID, "병원행정사", "private", "(사)대한병원행정관리자협회",
         "등록완료", "등급없음", "2008-0033"),
    )
    create_schema(connection)
    connection.execute("INSERT INTO source_dataset (id) VALUES ('other')")
    return connection


class HospitalAdminExamTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.evidence = verify_official_sources()
        cls.event = build_event(cls.evidence)

    def test_exact_qualification_and_superseding_dates(self) -> None:
        self.assertEqual(self.evidence["registration_number"], "2008-0033")
        self.assertEqual(self.evidence["2025_single_grade_acquirers"], 1689)
        self.assertEqual(self.event["qualification_id"], QID)
        self.assertEqual(self.event["registration_end"], "2026-10-15")
        self.assertEqual(self.event["exam_start"], "2026-11-08")
        self.assertEqual(self.event["result_date"], "2026-11-26")
        self.assertEqual(self.event["exam_start_time"], "09:00")
        self.assertNotIn("2027", self.event["exam_title"])

    def test_import_is_idempotent_without_touching_shared_catalog(self) -> None:
        with closing(memory_catalog()) as connection:
            first = import_event(connection, self.event)
            second = import_event(connection, self.event)
            self.assertEqual((first["before"], first["after"]), (0, 1))
            self.assertEqual((second["before"], second["after"], second["replaced"]),
                             (1, 1, 1))
            row = connection.execute(
                "SELECT exam_start,registration_end,result_date FROM exam_event WHERE id=?",
                (EVENT_ID,),
            ).fetchone()
            self.assertEqual(row, ("2026-11-08", "2026-10-15", "2026-11-26"))
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_duplicate_same_sitting_is_rejected(self) -> None:
        with closing(memory_catalog()) as connection:
            other = empty_event("other:hospital-admin", "other", 1, "병원행정사", {})
            other.update(qualification_id=QID, exam_start="2026-11-08")
            connection.execute(INSERT_EVENT, other)
            with self.assertRaisesRegex(ValueError, "Another source"):
                import_event(connection, self.event)
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,),
            ).fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
