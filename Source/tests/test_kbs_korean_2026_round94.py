"""The KBS 94th-round importer preserves the already saved 2027 rounds."""

import sqlite3
import unittest
from contextlib import closing

from build_exam_events import INSERT_EVENT, create_schema, empty_event
from import_kbs_korean_2026_round94 import (
    BODY, NAME, QID, SOURCE_ID, build_events, import_events,
    validate_sources, verify_catalog,
)


class KbsKoreanRound94Tests(unittest.TestCase):
    def make_catalog(self):
        connection = sqlite3.connect(":memory:")
        connection.execute("PRAGMA foreign_keys=ON")
        connection.executescript(
            """CREATE TABLE qualification (
                   id TEXT PRIMARY KEY, family TEXT, name TEXT, managing_body TEXT,
                   status TEXT, registration_number TEXT
               );
               CREATE TABLE source_dataset (
                   id TEXT PRIMARY KEY, title TEXT, provider TEXT,
                   source_url TEXT, raw_path TEXT, retrieved_at_kst TEXT,
                   source_modified_at TEXT, sha256 TEXT, raw_row_count INTEGER
               );"""
        )
        connection.execute(
            "INSERT INTO qualification VALUES (?,?,?,?,?,?)",
            (QID, "private", NAME, BODY, "등록완료", "2008-0050"),
        )
        create_schema(connection)
        connection.execute("INSERT INTO source_dataset (id) VALUES ('kbs-korean-2027-plan')")
        future = empty_event("kbs-korean-2027-plan:95", "kbs-korean-2027-plan", 1, NAME, {})
        future.update(qualification_id=QID, round_label="제95회", exam_start="2027-02-20")
        connection.execute(INSERT_EVENT, future)
        return connection

    def test_official_threshold_dates_and_repeatable_import(self):
        self.assertGreaterEqual(validate_sources()["pqi_2025_acquisitions"], 1000)
        event, = build_events()
        self.assertEqual(event["qualification_id"], QID)
        self.assertEqual(event["round_label"], "제94회")
        self.assertEqual(event["registration_start"], "2026-11-02")
        self.assertEqual(event["registration_end"], "2026-12-04")
        self.assertEqual(event["exam_start"], "2026-12-20")
        self.assertEqual(event["result_date"], "2026-12-31")
        self.assertEqual(event["source_id"], SOURCE_ID)
        with closing(self.make_catalog()) as connection:
            future = connection.execute(
                "SELECT * FROM exam_event WHERE id='kbs-korean-2027-plan:95'"
            ).fetchone()
            first = import_events(connection, [event])
            second = import_events(connection, [event])
            self.assertEqual((first["events_before"], first["events_after"]), (1, 2))
            self.assertEqual((second["events_before"], second["events_after"]), (2, 2))
            self.assertEqual(second["replaced_source_events"], 1)
            self.assertEqual(connection.execute(
                "SELECT * FROM exam_event WHERE id='kbs-korean-2027-plan:95'"
            ).fetchone(), future)
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_duplicate_from_another_source_is_rejected(self):
        event, = build_events()
        with closing(self.make_catalog()) as connection:
            duplicate = empty_event("other:94", "kbs-korean-2027-plan", 2, NAME, {})
            duplicate.update(qualification_id=QID, round_label="제94회", exam_start="2026-12-20")
            connection.execute(INSERT_EVENT, duplicate)
            with self.assertRaisesRegex(ValueError, "already recorded"):
                verify_catalog(connection, [event])


if __name__ == "__main__":
    unittest.main()
