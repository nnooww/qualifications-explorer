"""Samil's 2026 last round must leave the 2027 source untouched."""

import sqlite3
import unittest
from contextlib import closing

from build_exam_events import INSERT_EVENT, create_schema, empty_event
from import_samil_2026_round8 import (
    QUALIFICATIONS, SOURCE_ID, build_events, import_events,
    validate_sources, verify_catalog,
)


class Samil2026Round8Tests(unittest.TestCase):
    def make_catalog(self):
        connection = sqlite3.connect(":memory:")
        connection.execute("PRAGMA foreign_keys=ON")
        connection.executescript(
            """CREATE TABLE qualification (
                   id TEXT PRIMARY KEY, family TEXT, name TEXT,
                   managing_body TEXT, status TEXT, registration_number TEXT,
                   accredited TEXT
               );
               CREATE TABLE source_dataset (
                   id TEXT PRIMARY KEY, title TEXT, provider TEXT,
                   source_url TEXT, raw_path TEXT, retrieved_at_kst TEXT,
                   source_modified_at TEXT, sha256 TEXT, raw_row_count INTEGER
               );"""
        )
        for qid, (name, _grade, number) in QUALIFICATIONS.items():
            connection.execute("INSERT INTO qualification VALUES (?,?,?,?,?,?,?)",
                               (qid, "private", name, "삼일회계법인", "등록완료", number, "공인"))
        create_schema(connection)
        connection.execute("INSERT INTO source_dataset (id) VALUES ('samil-2027-announcement')")
        future = empty_event("samil-2027-announcement:finance:1", "samil-2027-announcement",
                             1, "재경관리사", {})
        future.update(qualification_id="P:2008-0106", round_label="제1회",
                      exam_start="2027-01-30")
        connection.execute(INSERT_EVENT, future)
        return connection

    def test_official_dates_threshold_and_idempotence(self):
        evidence = validate_sources()
        self.assertGreaterEqual(evidence["finance_2025"]["없음(공인)"], 1000)
        self.assertGreaterEqual(evidence["accounting_2025"]["1급(공인)"], 1000)
        self.assertGreaterEqual(evidence["accounting_2025"]["2급(공인)"], 1000)
        events = build_events()
        self.assertEqual(len(events), 3)
        self.assertEqual({e["qualification_id"] for e in events},
                         {"P:2008-0106", "P:2008-0105"})
        self.assertEqual({e["round_label"] for e in events},
                         {"제8회", "제8회 1급", "제8회 2급"})
        for event in events:
            self.assertEqual(event["registration_start"], "2026-11-24")
            self.assertEqual(event["registration_end"], "2026-12-01")
            self.assertEqual(event["exam_start"], "2026-12-19")
            self.assertEqual(event["result_date"], "2026-12-24")
        with closing(self.make_catalog()) as connection:
            prior = connection.execute(
                "SELECT * FROM exam_event WHERE source_id='samil-2027-announcement'"
            ).fetchall()
            first = import_events(connection, events)
            second = import_events(connection, events)
            self.assertEqual((first["events_before"], first["events_after"]), (1, 4))
            self.assertEqual((second["events_before"], second["events_after"]), (4, 4))
            self.assertEqual(second["replaced_source_events"], 3)
            self.assertEqual(connection.execute(
                "SELECT * FROM exam_event WHERE source_id='samil-2027-announcement'"
            ).fetchall(), prior)
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_duplicate_from_other_source_is_rejected(self):
        events = build_events()
        with closing(self.make_catalog()) as connection:
            duplicate = empty_event("other:2026:8", "samil-2027-announcement", 2,
                                    "재경관리사", {})
            duplicate.update(qualification_id="P:2008-0106", round_label="제8회",
                             exam_start="2026-12-19")
            connection.execute(INSERT_EVENT, duplicate)
            with self.assertRaisesRegex(ValueError, "already recorded"):
                verify_catalog(connection, events)


if __name__ == "__main__":
    unittest.main()
