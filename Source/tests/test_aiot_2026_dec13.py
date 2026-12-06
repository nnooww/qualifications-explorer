"""Focused checks for the AIoT Association's December 2026 exams."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import date
from pathlib import Path

import import_aiot_2026_dec13 as aiot


class AiotDecemberExamTests(unittest.TestCase):
    def test_exact_official_rows_and_pqi_threshold(self):
        rows = aiot.read_official_rows()
        self.assertEqual(rows[2], aiot.EXPECTED_ROWS[1])
        self.assertEqual(rows[4], aiot.EXPECTED_ROWS[3])
        self.assertEqual(rows[5], aiot.EXPECTED_ROWS[4])
        acquisitions = aiot.reported_acquisitions()
        self.assertEqual(acquisitions["P:2015-002492"]["reported_sum"], 11282)
        self.assertEqual(acquisitions["P:2015-002492"]["single_grade_year_over_1000"],
                         {"year": "2017", "grade": "등급없음", "acquirers": 4809})
        events = aiot.build_events()
        self.assertEqual(len(events), 1)
        self.assertEqual([event["round_label"] for event in events], ["22회"])
        self.assertEqual([event["qualification_type"] for event in events], ["등록민간자격"])
        for event in events:
            self.assertEqual(event["registration_start"], "2026-10-05")
            self.assertEqual(event["registration_end"], "2026-11-13")
            self.assertEqual(event["exam_start"], "2026-12-13")
            self.assertEqual(event["exam_start_time"], "10:00")
            self.assertEqual(event["result_date"], "2026-12-25")
            self.assertEqual(date.fromisoformat(event["exam_start"]).weekday(), 6)
            self.assertLess(event["registration_end"], event["exam_start"])
            self.assertLess(event["exam_start"], event["result_date"])

    def test_import_is_idempotent_and_preserves_unrelated_events(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "catalog.sqlite3"
            with closing(sqlite3.connect(aiot.DATABASE, timeout=60)) as source, closing(sqlite3.connect(target)) as destination:
                source.backup(destination)
            events = aiot.build_events()
            with closing(sqlite3.connect(target)) as connection:
                connection.execute("PRAGMA foreign_keys=ON")
                with self.assertRaisesRegex(ValueError, "Only threshold-verified"):
                    aiot.import_events(connection, [
                        *events, {**events[0], "qualification_id": "P:2009-0203"},
                    ])
                unrelated_before = connection.execute(
                    "SELECT id, exam_start, result_date FROM exam_event WHERE source_id<>? ORDER BY id",
                    (aiot.SOURCE["id"],),
                ).fetchall()
                old = connection.execute(
                    "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (aiot.SOURCE["id"],),
                ).fetchone()[0]
                total_before = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
                first = aiot.import_events(connection, events)
                second = aiot.import_events(connection, events)
                unrelated_after = connection.execute(
                    "SELECT id, exam_start, result_date FROM exam_event WHERE source_id<>? ORDER BY id",
                    (aiot.SOURCE["id"],),
                ).fetchall()
                self.assertEqual(first["events_after"], total_before - old + 1)
                self.assertEqual(second["events_before"], second["events_after"])
                self.assertEqual(connection.execute(
                    "SELECT qualification_id FROM exam_event WHERE source_id=?", (aiot.SOURCE["id"],)
                ).fetchall(), [("P:2015-002492",)])
                self.assertEqual(unrelated_before, unrelated_after)
                self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])


if __name__ == "__main__":
    unittest.main()
