"""Verify archived issuer tables, date roles, and isolated repeatable import."""

import sqlite3
import unittest
from contextlib import closing

from build_exam_events import INSERT_EVENT, create_schema, empty_event
from import_energy_kspo_results_2026 import SOURCES, build_events, import_events, validate_sources


class EnergyKspoResultsTests(unittest.TestCase):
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
            "INSERT INTO qualification (id, family, name, managing_body) VALUES (?, ?, ?, ?)",
            [
                (source["qualification_id"], "national_professional", source["name"], source["body"])
                for source in SOURCES.values()
            ] + [("NP:무관한자격", "national_professional", "무관한자격", "다른 기관")],
        )
        create_schema(connection)
        connection.execute("INSERT INTO source_dataset (id) VALUES ('unrelated')")
        unrelated = empty_event("unrelated:1", "unrelated", 1, "무관한자격", {})
        unrelated.update(qualification_id="NP:무관한자격", exam_start="2027-01-01")
        connection.execute(INSERT_EVENT, unrelated)
        return connection

    def test_official_dates_and_idempotent_import(self):
        validate_sources()
        events = build_events()
        self.assertEqual(len(events), 4)
        self.assertEqual(
            [(e["qualification_id"], e["phase"], e["registration_start"],
              e["registration_end"], e["exam_start"], e["exam_end"], e["result_date"])
             for e in events],
            [
                ("NP:건축물에너지평가사", "written", "2026-04-20", "2026-04-28",
                 "2026-07-11", "2026-07-11", "2026-08-18"),
                ("NP:건축물에너지평가사", "practical", "2026-08-18", "2026-08-26",
                 "2026-10-24", "2026-10-24", "2026-12-11"),
                ("NP:건강운동관리사", "written", "2026-05-07", "2026-05-11",
                 "2026-06-13", "2026-06-13", "2026-06-29"),
                ("NP:건강운동관리사", "practical_or_oral", "2026-07-01", "2026-07-06",
                 "2026-07-11", "2026-07-12", "2026-12-18"),
            ],
        )
        for event in events:
            self.assertLess(event["exam_start"], "2026-12-04")
            self.assertTrue(event["source_record_url"].startswith("https://"))

        with closing(self.make_catalog()) as connection:
            unrelated_before = connection.execute("SELECT * FROM exam_event WHERE id='unrelated:1'").fetchone()
            first = import_events(connection, events)
            self.assertEqual((first["events_before"], first["events_after"]), (1, 5))
            second = import_events(connection, events)
            self.assertEqual((second["events_before"], second["events_after"]), (5, 5))
            self.assertEqual(second["replaced_source_events"], 4)
            self.assertEqual(
                connection.execute("SELECT * FROM exam_event WHERE id='unrelated:1'").fetchone(),
                unrelated_before,
            )
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_duplicate_stage_from_other_source_is_rejected(self):
        events = build_events()
        with closing(self.make_catalog()) as connection:
            duplicate = empty_event("unrelated:2", "unrelated", 2, events[1]["qualification_name"], {})
            duplicate.update(
                qualification_id=events[1]["qualification_id"],
                exam_start=events[1]["exam_start"],
                phase=events[1]["phase"],
            )
            connection.execute(INSERT_EVENT, duplicate)
            with self.assertRaisesRegex(ValueError, "already recorded"):
                import_events(connection, events)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0], 2)


if __name__ == "__main__":
    unittest.main()
