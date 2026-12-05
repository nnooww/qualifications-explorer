"""The last 2026 KACTA round is separate from the 2027 source."""

import sqlite3
import unittest
from contextlib import closing

from build_exam_events import INSERT_EVENT, create_schema, empty_event
from import_kacta_2026_dec import (
    SERIES, SOURCE_ID, build_events, import_events, verify_catalog,
)


class Kacta2026DecemberTests(unittest.TestCase):
    def make_catalog(self):
        connection = sqlite3.connect(":memory:")
        connection.execute("PRAGMA foreign_keys=ON")
        connection.executescript(
            """CREATE TABLE qualification (
                   id TEXT PRIMARY KEY, family TEXT, name TEXT,
                   managing_body TEXT, status TEXT, registration_number TEXT
               );
               CREATE TABLE source_dataset (
                   id TEXT PRIMARY KEY, title TEXT, provider TEXT,
                   source_url TEXT, raw_path TEXT, retrieved_at_kst TEXT,
                   source_modified_at TEXT, sha256 TEXT, raw_row_count INTEGER
               );"""
        )
        for name, spec in SERIES.items():
            qid = spec["qid"]
            connection.execute(
                "INSERT INTO qualification VALUES (?,?,?,?,?,?)",
                (qid, "private", name, "한국세무사회", "등록완료", qid[2:]),
            )
        connection.execute(
            "INSERT INTO source_dataset (id) VALUES ('kacpta-tax-exam-2027')"
        )
        create_schema(connection)
        future = empty_event("kacpta-tax-exam-2027:전산세무회계:130",
                             "kacpta-tax-exam-2027", 1, "전산세무회계", {})
        future.update(qualification_id="P:2008-0259", round_label="제130회",
                      exam_start="2027-01-30")
        connection.execute(INSERT_EVENT, future)
        return connection

    def test_verified_dates_threshold_and_idempotence(self):
        events, evidence = build_events()
        self.assertEqual(len(events), 3)
        self.assertEqual({e["qualification_id"] for e in events},
                         {"P:2008-0259", "P:2008-0261", "P:2008-0260"})
        self.assertEqual({e["round_label"] for e in events},
                         {"제129회", "제126회", "제100회"})
        for item in evidence.values():
            self.assertGreater(item["minimum_cumulative_acquisitions"], 1000)
        for event in events:
            self.assertEqual(event["registration_start"], "2026-11-05")
            self.assertEqual(event["registration_end"], "2026-11-11")
            self.assertEqual(event["exam_start"], "2026-12-05")
            self.assertEqual(event["result_date"], "2026-12-24")
        with closing(self.make_catalog()) as connection:
            prior = connection.execute(
                "SELECT * FROM exam_event WHERE source_id='kacpta-tax-exam-2027'"
            ).fetchall()
            first = import_events(connection, events)
            second = import_events(connection, events)
            self.assertEqual((first["events_before"], first["events_after"]), (1, 4))
            self.assertEqual((second["events_before"], second["events_after"]), (4, 4))
            self.assertEqual(second["replaced_source_events"], 3)
            self.assertEqual(connection.execute(
                "SELECT * FROM exam_event WHERE source_id='kacpta-tax-exam-2027'"
            ).fetchall(), prior)
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_other_source_duplicate_is_rejected(self):
        events, _evidence = build_events()
        with closing(self.make_catalog()) as connection:
            duplicate = empty_event("other:2026:129", "kacpta-tax-exam-2027", 2,
                                    "전산세무회계", {})
            duplicate.update(qualification_id="P:2008-0259", round_label="제129회",
                             exam_start="2026-12-05")
            connection.execute(INSERT_EVENT, duplicate)
            with self.assertRaisesRegex(ValueError, "already recorded"):
                verify_catalog(connection, events)


if __name__ == "__main__":
    unittest.main()
