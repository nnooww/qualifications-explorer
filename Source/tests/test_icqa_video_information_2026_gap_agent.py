"""Verify the exact registration and independently saved fourth round."""

from __future__ import annotations

import sqlite3
import sys
import unittest
from contextlib import closing
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from import_icqa_video_information_2026_gap_agent import (  # noqa: E402
    QID, SOURCE_ID, import_rows, official_rows,
)


class IcqaVideoInformationGapTests(unittest.TestCase):
    def test_official_calendar_has_four_exact_rounds(self) -> None:
        rows = official_rows()
        self.assertEqual([row["exam_date"] for row in rows], [
            "2026-03-08", "2026-06-21", "2026-09-13", "2026-12-06",
        ])
        self.assertEqual([row["result_date"] for row in rows], [
            "2026-03-17", "2026-06-30", "2026-09-22", "2026-12-15",
        ])

    def test_import_preserves_notice_and_is_idempotent(self) -> None:
        with closing(sqlite3.connect(":memory:")) as connection:
            with closing(sqlite3.connect(ROOT / "catalog.sqlite3")) as source:
                source.backup(connection)
            original = connection.execute(
                "SELECT id,exam_start,result_date FROM exam_event "
                "WHERE qualification_id=? AND schedule_year='2026'",
                (QID,),
            ).fetchall()
            self.assertEqual(len(original), 4)
            rows = official_rows()
            import_rows(connection, rows)
            import_rows(connection, rows)
            after = connection.execute(
                "SELECT id,exam_start,result_date FROM exam_event WHERE qualification_id=? "
                "AND schedule_year='2026' ORDER BY exam_start", (QID,),
            ).fetchall()
            self.assertEqual(len(after), 4)
            self.assertTrue(set(original).issubset(set(after)))
            self.assertEqual(connection.execute(
                "SELECT COUNT(*),MIN(exam_start),MAX(exam_start) FROM exam_event "
                "WHERE source_id=?", (SOURCE_ID,),
            ).fetchone(), (3, "2026-03-08", "2026-09-13"))
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])


if __name__ == "__main__":
    unittest.main()
