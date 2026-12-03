from __future__ import annotations

import sqlite3
import unittest
from contextlib import closing

import import_koles_exam_2026 as koles


class Koles2026ExamTests(unittest.TestCase):
    def test_two_published_courses_match_current_registrations(self):
        windows = koles.official_windows()
        self.assertEqual({weeks: len(values) for weeks, values in windows.items()},
                         {4: 9, 5: 10})
        with closing(sqlite3.connect(koles.ROOT / "catalog.sqlite3")) as connection:
            koles.catalog_identities(connection)
        events = koles.build_events(windows)
        self.assertEqual(len(events), 19)
        self.assertEqual({event["qualification_id"] for event in events},
                         {"P:2015-001844", "P:2021-000238"})
        self.assertTrue(all(event["phase"] == "unspecified" for event in events))

    def test_saved_events_and_source(self):
        with closing(sqlite3.connect(koles.ROOT / "catalog.sqlite3")) as connection:
            rows = connection.execute(
                "SELECT qualification_id,COUNT(*),MIN(exam_start),MAX(exam_end) "
                "FROM exam_event WHERE source_id=? GROUP BY qualification_id",
                (koles.SOURCE_ID,),
            ).fetchall()
            source = connection.execute(
                "SELECT source_url FROM source_dataset WHERE id=?", (koles.SOURCE_ID,)
            ).fetchone()
        self.assertEqual(rows, [
            ("P:2015-001844", 9, "2026-11-16", "2027-01-25"),
            ("P:2021-000238", 10, "2026-11-16", "2027-02-01"),
        ])
        self.assertEqual(source, (koles.SOURCE_URL,))


if __name__ == "__main__":
    unittest.main()
