"""Verify issuer-published barista exam sessions and PQI identity."""

from __future__ import annotations

import sqlite3
import unittest
from contextlib import closing

from import_barista_2027 import ROOT, QUALIFICATION_ID, build_events, catalog_identity, official_rows


class Barista2027Tests(unittest.TestCase):
    def test_both_grades_have_only_actual_written_and_practical_exams(self) -> None:
        for grade in (1, 2):
            with self.subTest(grade=grade):
                rows = official_rows(grade)
                self.assertEqual(len(rows), 27)
                self.assertEqual(sum(row["stage"] == "필기" for row in rows), 9)
                self.assertEqual(sum(row["stage"] == "실기" for row in rows), 18)
                self.assertTrue(all(row["variant"] == 2 for row in rows if row["stage"] == "필기"))
                self.assertEqual(rows[0]["시험"][0], "2027-01-09")
                self.assertEqual(rows[-1]["시험"][1], "2028-02-20")

    def test_events_link_only_exact_current_barista_registration(self) -> None:
        with closing(sqlite3.connect(ROOT / "catalog.sqlite3")) as connection:
            identity = catalog_identity(connection)
        events = [event for grade in (1, 2)
                  for event in build_events(grade, official_rows(grade), identity)]
        self.assertEqual(len(events), 54)
        self.assertEqual({event["qualification_id"] for event in events}, {QUALIFICATION_ID})
        self.assertEqual(len({event["id"] for event in events}), 54)
        self.assertEqual({event["phase"] for event in events}, {"written", "practical"})


if __name__ == "__main__":
    unittest.main()
