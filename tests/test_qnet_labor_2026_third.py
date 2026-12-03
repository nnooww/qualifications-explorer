from __future__ import annotations

import sqlite3
import unittest
from contextlib import closing

import import_qnet_labor_2026_third as labor


class QnetLaborThird2026Tests(unittest.TestCase):
    def test_official_table_has_only_reviewed_third_stage(self):
        row = labor.official_row()
        self.assertEqual(row["exam_start"], "2026-11-27")
        self.assertEqual(row["result_date"], "2026-12-09")
        with closing(sqlite3.connect(labor.ROOT / "catalog.sqlite3")) as connection:
            labor.catalog_identity(connection, row)

    def test_saved_event_is_linked_to_labor_consultant(self):
        with closing(sqlite3.connect(labor.ROOT / "catalog.sqlite3")) as connection:
            rows = connection.execute(
                "SELECT qualification_id,exam_start,phase,exam_title "
                "FROM exam_event WHERE source_id=?", (labor.SOURCE_ID,),
            ).fetchall()
        self.assertEqual(rows, [(
            "NP:공인노무사", "2026-11-27", "practical_or_oral",
            "2026년 제35회 공인노무사 3차 면접",
        )])


if __name__ == "__main__":
    unittest.main()
