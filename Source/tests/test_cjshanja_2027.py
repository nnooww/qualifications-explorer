"""Check issuer-confirmed 2027 대한민국한자검정시험 rounds."""

from __future__ import annotations

import sqlite3
import unittest
from contextlib import closing

from import_cjshanja_2027 import ROOT, QUALIFICATION_ID, build_events, catalog_identity, official_rows


class Cjshanja2027Tests(unittest.TestCase):
    def test_four_complete_rounds_in_official_table(self) -> None:
        rows = official_rows()
        self.assertEqual([row["round"] for row in rows], [27, 28, 29, 30])
        self.assertEqual([row["exam_start"] for row in rows],
                         ["2027-02-13", "2027-05-22", "2027-08-21", "2027-11-20"])

    def test_exact_current_registration(self) -> None:
        with closing(sqlite3.connect(ROOT / "catalog.sqlite3")) as connection:
            identity = catalog_identity(connection)
        events = build_events(official_rows(), identity)
        self.assertEqual(len(events), 4)
        self.assertEqual({event["qualification_id"] for event in events}, {QUALIFICATION_ID})
        self.assertEqual(len({event["id"] for event in events}), 4)


if __name__ == "__main__":
    unittest.main()
