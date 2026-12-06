"""CPPG 47/48 history must not displace the verified 49th sitting."""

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

from import_cppg_2026_round47_48_it_agent import (  # noqa: E402
    QID, SOURCE_ID, import_rows, official_rows,
)


class CppgHistoryTests(unittest.TestCase):
    def test_exact_official_rounds_and_registration_number(self) -> None:
        rows = official_rows()
        self.assertEqual([(r["round"], r["registration_start"], r["registration_end"],
                           r["exam_date"], r["result_date"]) for r in rows], [
            (47, "2026-02-11", "2026-04-01", "2026-04-12", "2026-04-29"),
            (48, "2026-06-24", "2026-08-12", "2026-08-23", "2026-09-09"),
        ])

    def test_idempotent_import_preserves_later_round(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            copy = Path(temp) / "catalog.sqlite3"
            shutil.copyfile(ROOT / "catalog.sqlite3", copy)
            with closing(sqlite3.connect(copy)) as connection:
                original = connection.execute(
                    "SELECT id,exam_start,result_date FROM exam_event WHERE qualification_id=? "
                    "AND source_id='cppg-2026-49'", (QID,),
                ).fetchall()
                self.assertEqual(len(original), 1)
                rows = official_rows()
                import_rows(connection, rows)
                import_rows(connection, rows)
                after = connection.execute(
                    "SELECT id,exam_start,result_date FROM exam_event WHERE qualification_id=?",
                    (QID,),
                ).fetchall()
                self.assertEqual(len(after), 3)
                self.assertTrue(set(original).issubset(set(after)))
                self.assertEqual(connection.execute(
                    "SELECT count(*),max(exam_start) FROM exam_event WHERE source_id=?",
                    (SOURCE_ID,),
                ).fetchone(), (2, "2026-08-23"))
                self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])


if __name__ == "__main__":
    unittest.main()
