"""Verify the restricted 2027 grade-3 water-manager special examination."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import import_qnet_water_grade3_special_2027 as water


class WaterGradeThreeSpecialTests(unittest.TestCase):
    def test_source_specifies_only_second_stage_for_previous_passers(self):
        row = water.official_special_exam_row()
        self.assertEqual(row["pdf_page"], 2)
        self.assertEqual(row["eligible_from_rounds"], [37, 38, 39, 40])
        events = water.build_events()
        self.assertEqual(len(events), 1)
        event = events[0]
        self.assertEqual(event["qualification_id"], "NP:정수시설운영관리사")
        self.assertEqual(event["qualification_name"], "정수시설운영관리사")
        self.assertIn("정수시설운영관리사3급", event["exam_title"])
        self.assertIn("제37~40회 3급 1차 합격자", event["exam_title"])
        self.assertIn("한정", event["exam_kind"])
        self.assertIn("2차 특별시험", event["round_label"])
        self.assertNotIn("1차 시험", event["exam_kind"])
        self.assertEqual((event["registration_start"], event["registration_end"]),
                         ("2027-05-10", "2027-05-14"))
        self.assertEqual((event["exam_start"], event["result_date"]),
                         ("2027-06-12", "2027-08-18"))
        self.assertEqual(event["exam_location"], "서울, 부산, 광주, 대전")

    def test_reimport_on_copied_catalog_does_not_change_other_events(self):
        with tempfile.TemporaryDirectory() as directory:
            copied = Path(directory) / "catalog.sqlite3"
            with closing(sqlite3.connect(f"file:{water.DATABASE}?mode=ro", uri=True, timeout=60)) as source:
                with closing(sqlite3.connect(copied)) as target:
                    source.backup(target)
            events = water.build_events()
            with closing(sqlite3.connect(copied)) as connection:
                connection.execute("PRAGMA foreign_keys=ON")
                old = connection.execute(
                    "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (water.SOURCE["id"],),
                ).fetchone()[0]
                unrelated_before = connection.execute(
                    "SELECT id, exam_start, result_date FROM exam_event WHERE source_id<>? ORDER BY id",
                    (water.SOURCE["id"],),
                ).fetchall()
                first = water.import_events(connection, events)
                second = water.import_events(connection, events)
                unrelated_after = connection.execute(
                    "SELECT id, exam_start, result_date FROM exam_event WHERE source_id<>? ORDER BY id",
                    (water.SOURCE["id"],),
                ).fetchall()
                self.assertEqual(first["events_after"], first["events_before"] - old + 1)
                self.assertEqual(second["events_before"], second["events_after"])
                self.assertEqual(unrelated_before, unrelated_after)
                self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])


if __name__ == "__main__":
    unittest.main()
