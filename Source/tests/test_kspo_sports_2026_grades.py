"""Check official KSPO grade dates without confusing final and stage results."""

import sqlite3
import unittest
from contextlib import closing

from build_exam_events import INSERT_EVENT, create_schema, empty_event
from import_kspo_sports_2026_grades import (
    BODY, FINAL_RESULT, NAME, QID, SOURCES, build_events, import_events,
    validate_sources, verify_catalog,
)


class KspoSportsGradeTests(unittest.TestCase):
    def make_catalog(self):
        connection = sqlite3.connect(":memory:")
        connection.execute("PRAGMA foreign_keys=ON")
        connection.executescript(
            """CREATE TABLE qualification (
                   id TEXT PRIMARY KEY, family TEXT, name TEXT, managing_body TEXT
               );
               CREATE TABLE source_dataset (
                   id TEXT PRIMARY KEY, title TEXT, provider TEXT,
                   source_url TEXT, raw_path TEXT, retrieved_at_kst TEXT,
                   source_modified_at TEXT, sha256 TEXT, raw_row_count INTEGER
               );"""
        )
        connection.executemany(
            "INSERT INTO qualification (id,family,name,managing_body) VALUES (?,?,?,?)",
            [(QID, "national_professional", NAME, BODY),
             ("NP:unrelated", "national_professional", "무관한자격", "다른 기관")],
        )
        create_schema(connection)
        connection.execute("INSERT INTO source_dataset (id) VALUES ('unrelated')")
        unrelated = empty_event("unrelated:1", "unrelated", 1, "무관한자격", {})
        unrelated.update(qualification_id="NP:unrelated", exam_start="2027-05-01")
        connection.execute(INSERT_EVENT, unrelated)
        return connection

    def test_stage_dates_and_repeatable_import(self):
        self.assertEqual(set(validate_sources()), {"PSC1", "DSC1"})
        events = build_events()
        self.assertEqual(len(events), 4)
        self.assertEqual({event["qualification_id"] for event in events}, {QID})
        self.assertEqual({event["exam_start"] for event in events},
                         {"2026-02-02", "2026-04-18", "2026-05-26"})
        self.assertEqual({event["result_date"] for event in events},
                         {"2026-03-06", "2026-05-08", "2026-07-15"})
        self.assertTrue(all(event["result_date"] != FINAL_RESULT for event in events))
        self.assertTrue(all(event["exam_end"] < FINAL_RESULT for event in events))
        with closing(self.make_catalog()) as connection:
            unrelated_before = connection.execute("SELECT * FROM exam_event WHERE id='unrelated:1'").fetchone()
            first = import_events(connection, events)
            second = import_events(connection, events)
            self.assertEqual((first["events_before"], first["events_after"]), (1, 5))
            self.assertEqual((second["events_before"], second["events_after"]), (5, 5))
            self.assertEqual(second["replaced_source_events"], 4)
            self.assertEqual(connection.execute("SELECT * FROM exam_event WHERE id='unrelated:1'").fetchone(),
                             unrelated_before)
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_duplicate_same_grade_is_rejected(self):
        event = next(item for item in build_events() if item["id"].endswith(":written"))
        with closing(self.make_catalog()) as connection:
            duplicate = empty_event("unrelated:2", "unrelated", 2, NAME, {})
            duplicate.update(qualification_id=QID, exam_start=event["exam_start"],
                             exam_end=event["exam_end"], phase=event["phase"],
                             exam_title=event["exam_title"])
            connection.execute(INSERT_EVENT, duplicate)
            with self.assertRaisesRegex(ValueError, "already recorded"):
                verify_catalog(connection, [event])


if __name__ == "__main__":
    unittest.main()
