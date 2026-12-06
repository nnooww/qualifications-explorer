"""The ICQA backfill must preserve separately sourced current stages."""

from __future__ import annotations

import shutil
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from import_icqa_network_2026_history_it_agent import (  # noqa: E402
    QID, SOURCE_ID, import_rows, missing_rows, official_rows,
)


class IcqaNetworkHistoryTests(unittest.TestCase):
    def test_official_table_has_both_grades_and_only_ten_unsaved_stages(self) -> None:
        all_rows = official_rows()
        missing = missing_rows(all_rows)
        self.assertEqual((len(all_rows), len(missing)), (12, 10))
        self.assertEqual({row["grade"] for row in missing}, {"1급", "2급"})
        self.assertEqual({row["phase_raw"] for row in missing}, {"필기", "실기"})
        self.assertTrue(all(row["exam_date"].startswith("2026-") for row in missing))

    def test_import_keeps_existing_notices_and_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            copy = Path(temp) / "catalog.sqlite3"
            shutil.copyfile(ROOT / "catalog.sqlite3", copy)
            with closing(sqlite3.connect(copy)) as connection:
                original = connection.execute(
                    "SELECT id,exam_start,result_date FROM exam_event "
                    "WHERE qualification_id=? AND source_id IN "
                    "('icqa-2026-nov29-results','icqa-2026-december') "
                    "ORDER BY exam_start", (QID,),
                ).fetchall()
                self.assertEqual(len(original), 2)
                rows = missing_rows(official_rows())
                import_rows(connection, rows)
                import_rows(connection, rows)
                after = connection.execute(
                    "SELECT id,exam_start,result_date FROM exam_event "
                    "WHERE qualification_id=? ORDER BY exam_start", (QID,),
                ).fetchall()
                self.assertEqual(len(after), 12)
                self.assertTrue(set(original).issubset(set(after)))
                self.assertEqual(connection.execute(
                    "SELECT COUNT(*),MIN(exam_start),MAX(exam_start) FROM exam_event "
                    "WHERE source_id=?", (SOURCE_ID,),
                ).fetchone(), (10, "2026-02-01", "2026-11-01"))
                self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])


if __name__ == "__main__":
    unittest.main()
