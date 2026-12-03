"""Verify the official AT calendar and exact current PQI registration."""

from __future__ import annotations

import sqlite3
import unittest
from contextlib import closing

from import_at_2027 import ROOT, QUALIFICATION_ID, build_events, catalog_identity, official_rows


class At2027Tests(unittest.TestCase):
    def test_official_calendar_has_eight_ordered_2027_rounds(self) -> None:
        rows = official_rows()
        self.assertEqual([row["round"] for row in rows], list(range(96, 104)))
        self.assertEqual(rows[0]["exam_start"], "2027-02-27")
        self.assertEqual(rows[-1]["exam_start"], "2027-12-18")
        self.assertTrue(all(row["registration_end"] < row["exam_start"] < row["result_date"] for row in rows))

    def test_events_link_only_exact_at_registration(self) -> None:
        with closing(sqlite3.connect(ROOT / "catalog.sqlite3")) as connection:
            identity = catalog_identity(connection)
        events = build_events(official_rows(), identity)
        self.assertEqual(len(events), 8)
        self.assertEqual({event["qualification_id"] for event in events}, {QUALIFICATION_ID})
        self.assertEqual(len({event["id"] for event in events}), 8)


if __name__ == "__main__":
    unittest.main()
