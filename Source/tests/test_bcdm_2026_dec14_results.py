"""Check BCDM's two precise 2026 rounds and an isolated, repeatable import."""

import sqlite3
import unittest
from contextlib import closing

from build_exam_events import INSERT_EVENT, create_schema, empty_event
from import_bcdm_2026_dec14_results import (
    BODY, NAME, NOTICES, QID, build_events, import_events, validate_sources,
)


class EnterpriseDisasterDecemberResultsTests(unittest.TestCase):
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
            [
                (QID, "national_professional", NAME, BODY),
                ("NP:무관한자격", "national_professional", "무관한자격", "다른 기관"),
            ],
        )
        create_schema(connection)
        connection.execute("INSERT INTO source_dataset (id) VALUES ('unrelated')")
        unrelated = empty_event("unrelated:1", "unrelated", 1, "무관한자격", {})
        unrelated.update(qualification_id="NP:무관한자격", exam_start="2027-01-01")
        connection.execute(INSERT_EVENT, unrelated)
        return connection

    def test_official_rounds_and_idempotent_import(self):
        validate_sources()
        events = build_events()
        self.assertEqual(len(events), 2)
        self.assertEqual(
            [(e["round_label"], e["registration_start"], e["registration_end"],
              e["exam_start"], e["exam_start_time"], e["result_date"])
             for e in events],
            [
                ("제51회, 실무분야", "2026-11-02", "2026-11-16", "2026-11-21", "10:00", "2026-12-14"),
                ("제19회, 우수기업 인증평가분야", "2026-11-02", "2026-11-16", "2026-11-21", "10:00", "2026-12-14"),
            ],
        )
        self.assertEqual([n["exam_time"] for n in NOTICES], ["10:00~11:40", "10:00~12:00"])
        self.assertTrue(all(e["exam_start"] < "2026-12-04" < e["result_date"] for e in events))
        self.assertEqual({e["source_record_url"] for e in events}, {n["url"] for n in NOTICES})
        with closing(self.make_catalog()) as connection:
            unrelated_before = connection.execute("SELECT * FROM exam_event WHERE id='unrelated:1'").fetchone()
            first = import_events(connection, events)
            self.assertEqual((first["events_before"], first["events_after"]), (1, 3))
            second = import_events(connection, events)
            self.assertEqual((second["events_before"], second["events_after"]), (3, 3))
            self.assertEqual(second["replaced_source_events"], 2)
            self.assertEqual(
                connection.execute("SELECT * FROM exam_event WHERE id='unrelated:1'").fetchone(),
                unrelated_before,
            )
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_other_source_duplicate_round_is_rejected(self):
        events = build_events()
        with closing(self.make_catalog()) as connection:
            duplicate = empty_event("unrelated:2", "unrelated", 2, NAME, {})
            duplicate.update(
                qualification_id=QID,
                round_label=events[0]["round_label"],
                exam_start=events[0]["exam_start"],
            )
            connection.execute(INSERT_EVENT, duplicate)
            with self.assertRaisesRegex(ValueError, "already recorded"):
                import_events(connection, events)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0], 2)


if __name__ == "__main__":
    unittest.main()
