"""Check official regular/occasional rows and preserve later occasional rounds."""

import sqlite3
import unittest
from contextlib import closing

from build_exam_events import INSERT_EVENT, create_schema, empty_event
from import_eomun_hanja_2026_nov_results import (
    BODY, NAME, QID, build_events, import_events, validated_rows, verify_catalog,
)


class EomunNovemberResultsTests(unittest.TestCase):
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
        connection.execute(
            "INSERT INTO qualification (id,family,name,managing_body) VALUES (?,?,?,?)",
            (QID, "private", NAME, BODY),
        )
        create_schema(connection)
        connection.execute("INSERT INTO source_dataset (id) VALUES ('existing')")
        for round_no in (21, 22):
            event = empty_event(f"existing:{round_no}", "existing", round_no, NAME, {})
            event.update(qualification_id=QID, exam_start="2026-12-19",
                         round_label=f"제{round_no}회 수시", result_date="2027-01-15")
            connection.execute(INSERT_EVENT, event)
        return connection

    def test_official_dates_and_preserved_existing_rounds(self):
        rows = validated_rows()
        self.assertEqual(rows["regular"][0], "115회")
        self.assertEqual(rows["occasional"][1], "제20회")
        events = build_events()
        self.assertEqual(len(events), 2)
        self.assertEqual({event["round_label"] for event in events},
                         {"제115회 정기", "제20회 수시"})
        self.assertEqual({event["exam_start"] for event in events}, {"2026-11-21"})
        self.assertEqual({event["result_date"] for event in events}, {"2026-12-18"})
        self.assertTrue(all(event["exam_end"] < "2026-12-05" for event in events))
        self.assertTrue(all(event["result_date"] > "2026-12-05" for event in events))
        with closing(self.make_catalog()) as connection:
            prior = connection.execute(
                "SELECT id,exam_start,result_date FROM exam_event WHERE source_id='existing' ORDER BY id"
            ).fetchall()
            first = import_events(connection, events)
            second = import_events(connection, events)
            self.assertEqual((first["events_before"], first["events_after"]), (2, 4))
            self.assertEqual((second["events_before"], second["events_after"]), (4, 4))
            self.assertEqual(second["replaced_source_events"], 2)
            self.assertEqual(connection.execute(
                "SELECT id,exam_start,result_date FROM exam_event WHERE source_id='existing' ORDER BY id"
            ).fetchall(), prior)
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_duplicate_same_round_from_another_source_is_rejected(self):
        event = build_events()[0]
        with closing(self.make_catalog()) as connection:
            duplicate = empty_event("existing:115", "existing", 115, NAME, {})
            duplicate.update(qualification_id=QID, exam_start=event["exam_start"],
                             round_label=event["round_label"])
            connection.execute(INSERT_EVENT, duplicate)
            with self.assertRaisesRegex(ValueError, "already recorded"):
                verify_catalog(connection, [event])


if __name__ == "__main__":
    unittest.main()
