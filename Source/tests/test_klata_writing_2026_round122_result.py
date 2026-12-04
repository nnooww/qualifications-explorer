"""The 122nd writing result comes from the issuer and remains safe to reimport."""

import sqlite3
import unittest
from contextlib import closing

from build_exam_events import INSERT_EVENT, create_schema, empty_event
from import_klata_writing_2026_round122_result import (
    BODY, NAME, QID, SOURCE_ID, build_events, import_events,
    validate_sources, verify_catalog,
)


class KlataWritingRound122Tests(unittest.TestCase):
    def make_catalog(self):
        connection = sqlite3.connect(":memory:")
        connection.execute("PRAGMA foreign_keys=ON")
        connection.executescript(
            """CREATE TABLE qualification (
                   id TEXT PRIMARY KEY, family TEXT, name TEXT,
                   managing_body TEXT, registration_number TEXT
               );
               CREATE TABLE source_dataset (
                   id TEXT PRIMARY KEY, title TEXT, provider TEXT,
                   source_url TEXT, raw_path TEXT, retrieved_at_kst TEXT,
                   source_modified_at TEXT, sha256 TEXT, raw_row_count INTEGER
               );"""
        )
        connection.execute(
            "INSERT INTO qualification VALUES (?,?,?,?,?)",
            (QID, "private", NAME, BODY, "2008-0123"),
        )
        create_schema(connection)
        connection.execute("INSERT INTO source_dataset (id) VALUES ('klata-2027')")
        future = empty_event("klata-2027:123", "klata-2027", 1, NAME, {})
        future.update(
            qualification_id=QID, round_label="제123회", exam_start="2027-01-16",
        )
        connection.execute(INSERT_EVENT, future)
        return connection

    def test_official_threshold_dates_and_repeatable_import(self):
        evidence = validate_sources()
        self.assertGreaterEqual(evidence["pqi_2024_acquisitions"], 1000)
        event, = build_events()
        self.assertEqual(event["qualification_id"], QID)
        self.assertEqual(event["round_label"], "제122회")
        self.assertEqual(event["registration_start"], "2026-10-19")
        self.assertEqual(event["registration_end"], "2026-11-09")
        self.assertEqual(event["exam_start"], "2026-11-21")
        self.assertEqual(event["result_date"], "2026-12-22")
        self.assertLess(event["exam_end"], "2026-12-05")
        self.assertGreater(event["result_date"], "2026-12-05")
        with closing(self.make_catalog()) as connection:
            prior = connection.execute(
                "SELECT * FROM exam_event WHERE id='klata-2027:123'"
            ).fetchone()
            first = import_events(connection, [event])
            second = import_events(connection, [event])
            self.assertEqual((first["events_before"], first["events_after"]), (1, 2))
            self.assertEqual((second["events_before"], second["events_after"]), (2, 2))
            self.assertEqual(second["replaced_source_events"], 1)
            self.assertEqual(connection.execute(
                "SELECT * FROM exam_event WHERE id='klata-2027:123'"
            ).fetchone(), prior)
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_other_source_same_round_is_rejected(self):
        event, = build_events()
        with closing(self.make_catalog()) as connection:
            duplicate = empty_event("other:122", "klata-2027", 2, NAME, {})
            duplicate.update(
                qualification_id=QID, round_label="제122회", exam_start="2026-11-21",
            )
            connection.execute(INSERT_EVENT, duplicate)
            with self.assertRaisesRegex(ValueError, "already recorded"):
                verify_catalog(connection, [event])


if __name__ == "__main__":
    unittest.main()
