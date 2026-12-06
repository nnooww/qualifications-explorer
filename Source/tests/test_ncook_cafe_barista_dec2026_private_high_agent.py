"""Independent source and memory-DB checks for venue-specific cafe barista exams."""

import sqlite3
import unittest
from contextlib import closing

from build_exam_events import INSERT_EVENT, create_schema, empty_event
from import_ncook_cafe_barista_dec2026_private_high_agent import (
    QID, SOURCE_ID, build_events, import_events, verify_official_sources,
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
        (QID, "카페바리스타", "private", "(사)한국식음료외식조리교육협회",
         "등록완료", "1급,2급", "2012-1118"),
    )
    create_schema(connection)
    connection.execute("INSERT INTO source_dataset (id) VALUES ('other')")
    return connection


class CafeBaristaDecemberTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.rows = verify_official_sources()
        cls.events = build_events(cls.rows)

    def test_issuer_identity_and_exact_three_venue_sittings(self) -> None:
        self.assertEqual({row["round"] for row in self.rows}, {"4054", "4055", "4056"})
        by_round = {event["source_record_id"].split(":")[2]: event for event in self.events}
        self.assertEqual(by_round["4056"]["phase"], "practical")
        self.assertEqual(by_round["4056"]["registration_start"], "2026-12-04")
        self.assertEqual(by_round["4056"]["registration_end"], "2026-12-07")
        self.assertEqual(by_round["4056"]["exam_start"], "2026-12-08")
        self.assertEqual(by_round["4056"]["result_date"], "2026-12-14")
        self.assertEqual(by_round["4055"]["exam_start"], "2026-12-10")
        self.assertEqual(by_round["4055"]["result_date"], "2026-12-11")
        self.assertEqual(by_round["4054"]["result_date"], "2026-12-15")
        self.assertTrue(all(event["exam_location"] in event["exam_title"] for event in self.events))

    def test_idempotent_import_and_duplicate_guard(self) -> None:
        with closing(memory_catalog()) as connection:
            first = import_events(connection, self.events)
            second = import_events(connection, self.events)
            self.assertEqual((first["before"], first["after"]), (0, 3))
            self.assertEqual((second["before"], second["after"], second["replaced"]),
                             (3, 3, 3))
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM exam_event WHERE qualification_id=? AND source_id=?",
                (QID, SOURCE_ID),
            ).fetchone()[0], 3)

        with closing(memory_catalog()) as connection:
            other = empty_event("other:cafe-barista", "other", 1, "카페바리스타", {})
            first = self.events[0]
            other.update(qualification_id=QID, exam_start=first["exam_start"],
                         phase=first["phase"], exam_location=first["exam_location"])
            connection.execute(INSERT_EVENT, other)
            with self.assertRaisesRegex(ValueError, "Another source"):
                import_events(connection, self.events)
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,),
            ).fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
