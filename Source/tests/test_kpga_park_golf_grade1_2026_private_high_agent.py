"""Check the issuer's regional park-golf exam without changing the shared DB."""

import sqlite3
import unittest

from build_exam_events import INSERT_EVENT, create_schema, empty_event
from import_kpga_park_golf_grade1_2026_private_high_agent import (
    EVENT_ID, EXAM_DATE, NOTICE_URL, QID, SOURCE_ID, build_event, import_event,
    verify_official_sources,
)


def memory_catalog() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.execute("PRAGMA foreign_keys=ON")
    connection.executescript("""
        CREATE TABLE qualification (
            id TEXT PRIMARY KEY, name TEXT, managing_body TEXT,
            status TEXT, grade TEXT, registration_number TEXT
        );
        CREATE TABLE source_dataset (
            id TEXT PRIMARY KEY, title TEXT, provider TEXT,
            source_url TEXT, raw_path TEXT, retrieved_at_kst TEXT,
            source_modified_at TEXT, sha256 TEXT, raw_row_count INTEGER
        );
    """)
    connection.execute(
        "INSERT INTO qualification VALUES (?,?,?,?,?,?)",
        (QID, "파크골프지도자", "사단법인 대한파크골프협회", "등록완료",
         "2급,1급", "2018-004718"),
    )
    create_schema(connection)
    connection.execute("INSERT INTO source_dataset (id) VALUES ('other')")
    return connection


class ParkGolfGrade1ExamTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.evidence = verify_official_sources()
        cls.event = build_event(cls.evidence)

    def test_exact_registration_and_regional_exam_date(self) -> None:
        self.assertEqual(self.evidence["2025_grade2_acquirers"], 7687)
        self.assertIn("www.kpga7330.com", NOTICE_URL)
        self.assertTrue(self.evidence["official_pdf_url"].startswith(
            "https://www.kpga7330.com/api/download?"))
        self.assertEqual(self.event["qualification_id"], QID)
        self.assertEqual(self.event["exam_start"], EXAM_DATE)
        self.assertIn("대전, 울산, 세종, 대학부 대상", self.event["exam_title"])
        self.assertIn("지역별", self.event["exam_title"])
        self.assertIsNone(self.event["registration_start"])
        self.assertIsNone(self.event["result_date"])

    def test_import_is_idempotent_and_keeps_unknown_dates_empty(self) -> None:
        with memory_catalog() as connection:
            first = import_event(connection, self.event)
            second = import_event(connection, self.event)
            self.assertEqual((first["before"], first["after"]), (0, 1))
            self.assertEqual((second["before"], second["after"], second["replaced"]),
                             (1, 1, 1))
            row = connection.execute(
                "SELECT exam_start,registration_start,result_date FROM exam_event WHERE id=?",
                (EVENT_ID,),
            ).fetchone()
            self.assertEqual(row, (EXAM_DATE, None, None))
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_duplicate_same_date_from_other_source_is_rejected(self) -> None:
        with memory_catalog() as connection:
            other = empty_event("other:park-golf", "other", 1, "파크골프지도자", {})
            other.update(qualification_id=QID, exam_start=EXAM_DATE)
            connection.execute(INSERT_EVENT, other)
            with self.assertRaisesRegex(ValueError, "Another source"):
                import_event(connection, self.event)
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,),
            ).fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
