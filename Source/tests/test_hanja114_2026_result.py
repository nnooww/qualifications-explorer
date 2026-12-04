"""Verify the archived official calendar and repeatable isolated import."""

import sqlite3
import unittest
from contextlib import closing

from build_exam_events import INSERT_EVENT, create_schema, empty_event
from import_hanja114_2026_result import (
    BODY, NAME, QID, SOURCE_ID, build_events, import_events, official_row,
    verify_catalog,
)


class Hanja114ResultTests(unittest.TestCase):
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
            [(QID, "private", NAME, BODY),
             ("P:unrelated", "private", "무관한자격", "다른 기관")],
        )
        create_schema(connection)
        connection.execute("INSERT INTO source_dataset (id) VALUES ('unrelated')")
        unrelated = empty_event("unrelated:1", "unrelated", 1, "무관한자격", {})
        unrelated.update(qualification_id="P:unrelated", exam_start="2027-05-01")
        connection.execute(INSERT_EVENT, unrelated)
        return connection

    def test_official_row_and_isolated_repeatable_import(self):
        self.assertEqual(official_row()[4], "2026-12-17 [목]")
        event, = build_events()
        self.assertEqual(event["qualification_id"], QID)
        self.assertEqual(event["phase"], "written")
        self.assertEqual((event["registration_start"], event["registration_end"]),
                         ("2026-10-13", "2026-10-22"))
        self.assertEqual(event["exam_start"], "2026-11-21")
        self.assertEqual(event["result_date"], "2026-12-17")
        self.assertLess(event["exam_end"], "2026-12-05")
        self.assertGreater(event["result_date"], "2026-12-05")
        with closing(self.make_catalog()) as connection:
            unchanged = connection.execute("SELECT * FROM exam_event WHERE id='unrelated:1'").fetchone()
            first = import_events(connection, [event])
            second = import_events(connection, [event])
            self.assertEqual((first["events_before"], first["events_after"]), (1, 2))
            self.assertEqual((second["events_before"], second["events_after"]), (2, 2))
            self.assertEqual(second["replaced_source_events"], 1)
            self.assertEqual(connection.execute("SELECT * FROM exam_event WHERE id='unrelated:1'").fetchone(),
                             unchanged)
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_duplicate_from_another_source_is_rejected(self):
        event, = build_events()
        with closing(self.make_catalog()) as connection:
            duplicate = empty_event("unrelated:2", "unrelated", 2, NAME, {})
            duplicate.update(qualification_id=QID, exam_start=event["exam_start"],
                             round_label=event["round_label"])
            connection.execute(INSERT_EVENT, duplicate)
            with self.assertRaisesRegex(ValueError, "already recorded"):
                verify_catalog(connection, [event])


if __name__ == "__main__":
    unittest.main()
