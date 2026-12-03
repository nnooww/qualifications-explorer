"""Check the Korean Language Society's grade-limited occasional sessions."""

from __future__ import annotations

import sqlite3
import unittest
from contextlib import closing

import import_hanja_eomun_2026_fall as eomun


class EomunHanja2026Tests(unittest.TestCase):
    def test_two_official_sessions_are_limited_to_grades_four_through_eight(self) -> None:
        rows = eomun.official_rows()
        self.assertEqual(
            [(row["round"], row["exam_date"], row["exam_time"]) for row in rows],
            [(21, "2026-12-19", "11:00"), (22, "2026-12-19", "14:00")],
        )
        self.assertTrue(all(tuple(row["eligible_grades"]) == eomun.GRADES for row in rows))
        with closing(sqlite3.connect(eomun.ROOT / "catalog.sqlite3")) as connection:
            events = eomun.build_events(rows, eomun.catalog_identity(connection))
        self.assertTrue(all("4급~8급 한정" in event["round_label"] for event in events))
        self.assertTrue(all(event["qualification_id"] == eomun.QUALIFICATION_ID
                            for event in events))

    def test_saved_events_have_distinct_times_and_pinned_source(self) -> None:
        with closing(sqlite3.connect(eomun.ROOT / "catalog.sqlite3")) as connection:
            rows = connection.execute(
                "SELECT exam_start_time,round_label FROM exam_event WHERE source_id=? "
                "ORDER BY exam_start_time", (eomun.SOURCE_ID,),
            ).fetchall()
            source = connection.execute(
                "SELECT sha256 FROM source_dataset WHERE id=?", (eomun.SOURCE_ID,),
            ).fetchone()
        self.assertEqual([row[0] for row in rows], ["11:00", "14:00"])
        self.assertTrue(all("4급~8급 한정" in row[1] for row in rows))
        self.assertEqual(source[0], eomun.EXPECTED_SHA256)


if __name__ == "__main__":
    unittest.main()
