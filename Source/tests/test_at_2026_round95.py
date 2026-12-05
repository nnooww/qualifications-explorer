"""AT 제95회 2026 dates do not overwrite the 2027 calendar."""

import sqlite3
import unittest
from contextlib import closing

from build_exam_events import INSERT_EVENT, create_schema, empty_event
from import_at_2026_round95 import (
    SOURCE_ID, build_events, import_events, parse_plan, verify_catalog,
)


class At2026Round95Tests(unittest.TestCase):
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
        connection.execute(
            "INSERT INTO qualification VALUES (?,?,?,?,?,?,?)",
            ("P:2013-1188", "private", "AT(Accounting Technician)",
             "한국공인회계사회", "등록완료", "2013-1188", "공인"),
        )
        connection.execute("INSERT INTO source_dataset (id) VALUES ('kicpa-at-2027')")
        create_schema(connection)
        future = empty_event("kicpa-at-2027:96", "kicpa-at-2027", 1,
                             "AT(Accounting Technician)", {})
        future.update(qualification_id="P:2013-1188", round_label="제96회",
                      exam_start="2027-02-27")
        connection.execute(INSERT_EVENT, future)
        return connection

    def test_official_dates_threshold_and_idempotence(self):
        plan = parse_plan()
        events, evidence = build_events()
        self.assertEqual(plan["pretest_start"], "2026-12-16")
        self.assertEqual(plan["pretest_end"], "2026-12-18")
        self.assertEqual(len(events), 1)
        self.assertEqual(set(evidence),
                         {"FAT 2급(공인)", "FAT 1급(공인)",
                          "TAT 2급(공인)", "TAT 1급(공인)"})
        self.assertTrue(all(x["acquisitions_in_one_year"] > 1000
                            for x in evidence.values()))
        event = events[0]
        self.assertEqual(event["registration_start"], "2026-12-03")
        self.assertEqual(event["registration_end"], "2026-12-10")
        self.assertEqual(event["exam_start"], "2026-12-19")
        self.assertEqual(event["result_date"], "2026-12-25")
        with closing(self.make_catalog()) as connection:
            prior = connection.execute(
                "SELECT * FROM exam_event WHERE source_id='kicpa-at-2027'"
            ).fetchall()
            first = import_events(connection, events)
            second = import_events(connection, events)
            self.assertEqual((first["events_before"], first["events_after"]), (1, 2))
            self.assertEqual((second["events_before"], second["events_after"]), (2, 2))
            self.assertEqual(second["replaced_source_events"], 1)
            self.assertEqual(connection.execute(
                "SELECT * FROM exam_event WHERE source_id='kicpa-at-2027'"
            ).fetchall(), prior)

    def test_other_source_duplicate_is_rejected(self):
        events, _ = build_events()
        with closing(self.make_catalog()) as connection:
            duplicate = empty_event("another:95", "kicpa-at-2027", 2,
                                    "AT(Accounting Technician)", {})
            duplicate.update(qualification_id="P:2013-1188", round_label="제95회",
                             exam_start="2026-12-19")
            connection.execute(INSERT_EVENT, duplicate)
            with self.assertRaisesRegex(ValueError, "already recorded"):
                verify_catalog(connection, events)


if __name__ == "__main__":
    unittest.main()
