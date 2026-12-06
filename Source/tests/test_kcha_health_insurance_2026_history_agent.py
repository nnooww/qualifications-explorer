"""The completed KCHA health-insurance sitting must not become a next exam."""

from __future__ import annotations

import shutil
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "web"))

from import_kcha_health_insurance_2026_history_agent import (  # noqa: E402
    QUALIFICATION_ID,
    ROOT as IMPORT_ROOT,
    SOURCE_ID,
    build_event,
    import_event,
    official_row,
)
import server  # noqa: E402


class KchaHealthInsuranceHistoryTests(unittest.TestCase):
    def test_exact_registration_grade_and_superseding_dates(self) -> None:
        row = official_row()
        self.assertEqual(IMPORT_ROOT, ROOT)
        self.assertEqual((row["registration_number"], row["grade"],
                          row["acquisitions_2025"]),
                         ("2008-0389", "등급없음", 1040))
        self.assertEqual((row["registration_end"], row["exam_date"],
                          row["result_date"]),
                         ("2026-10-15", "2026-11-08", "2026-11-26"))
        self.assertNotEqual(row["result_date"],
                            row["planned_result_date_in_exam_pdf"])
        event = build_event(row)
        self.assertEqual(event["phase"], "written")
        self.assertEqual(event["qualification_id"], QUALIFICATION_ID)
        self.assertEqual(event["exam_start_time"], "11:30")

    def test_temp_database_import_is_idempotent_and_has_no_next_exam(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            copy = Path(temp) / "catalog.sqlite3"
            shutil.copyfile(ROOT / "catalog.sqlite3", copy)
            with closing(sqlite3.connect(copy)) as connection:
                connection.row_factory = sqlite3.Row
                event = build_event(official_row())
                import_event(connection, event)
                import_event(connection, event)
                rows = connection.execute(
                    "SELECT qualification_id,registration_start,registration_end,"
                    "exam_start,result_date FROM exam_event WHERE source_id=?",
                    (SOURCE_ID,),
                ).fetchall()
                self.assertEqual([tuple(row) for row in rows], [
                    (QUALIFICATION_ID, "2026-09-09", "2026-10-15",
                     "2026-11-08", "2026-11-26"),
                ])
                self.assertEqual(connection.execute(
                    "SELECT COUNT(*) FROM exam_event WHERE qualification_id='P:2008-0033' "
                    "AND source_id=?", (SOURCE_ID,),
                ).fetchone()[0], 0)
                self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
                with patch.object(server, "date_today", return_value="2026-12-06"):
                    self.assertIsNone(server.next_saved_event(connection, QUALIFICATION_ID))
                    detail = server.qualification_detail(connection, QUALIFICATION_ID)
                    self.assertIsNotNone(detail)
                    self.assertIsNone(detail["qualification"]["next_exam_start"])
                    self.assertTrue(any(item["exam_start"] == "2026-11-08"
                                        for item in detail["exam_events"]))

    def test_wrong_catalog_identity_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            copy = Path(temp) / "catalog.sqlite3"
            shutil.copyfile(ROOT / "catalog.sqlite3", copy)
            with closing(sqlite3.connect(copy)) as connection:
                connection.execute(
                    "UPDATE qualification SET registration_number='2008-0033' "
                    "WHERE id=?", (QUALIFICATION_ID,),
                )
                with self.assertRaisesRegex(ValueError, "identity changed"):
                    import_event(connection, build_event(official_row()))


if __name__ == "__main__":
    unittest.main()
