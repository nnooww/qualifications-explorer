"""Source and staging-import checks for the 2026 기술거래사 retest."""

from __future__ import annotations

import sqlite3
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import import_technical_trader_retest_2026_20261206_agent as importer  # noqa: E402


class TechnicalTraderRetestChecks(unittest.TestCase):
    def test_retest_only_and_no_inferred_dates(self):
        event = importer.build_event()
        self.assertEqual(event["qualification_id"], "NP:기술거래사")
        self.assertEqual(event["exam_start"], "2026-11-05")
        self.assertEqual(event["phase"], "unspecified")
        self.assertEqual(event["phase_raw"], "등록교육 재시험")
        self.assertIn("재시험", event["exam_title"])
        self.assertIsNone(event["registration_start"])
        self.assertIsNone(event["result_date"])
        self.assertNotIn("1차", event["round_label"])

    def test_staging_import_is_idempotent_and_links_exact_qualification(self):
        live = sqlite3.connect(ROOT / "catalog.sqlite3")
        staged = sqlite3.connect(":memory:")
        try:
            for table in ("source_dataset", "qualification", "exam_event"):
                ddl = live.execute(
                    "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)
                ).fetchone()[0]
                staged.execute(ddl)
            qualification = live.execute(
                "SELECT * FROM qualification WHERE id=?", (importer.QID,)
            ).fetchone()
            self.assertIsNotNone(qualification)
            source_id = live.execute(
                "SELECT source_id FROM qualification WHERE id=?", (importer.QID,)
            ).fetchone()[0]
            source = live.execute(
                "SELECT * FROM source_dataset WHERE id=?", (source_id,)
            ).fetchone()
            self.assertIsNotNone(source)
            staged.execute(
                f"INSERT INTO source_dataset VALUES ({','.join('?' for _ in source)})", source
            )
            staged.execute(
                f"INSERT INTO qualification VALUES ({','.join('?' for _ in qualification)})",
                qualification,
            )
            event = importer.build_event()
            first = importer.import_event(staged, event)
            second = importer.import_event(staged, event)
            self.assertEqual(first["after"], 1)
            self.assertEqual(second["after"], 1)
            self.assertEqual(second["replaced"], 1)
            self.assertEqual(staged.execute("PRAGMA foreign_key_check").fetchall(), [])
            row = staged.execute(
                "SELECT qualification_id,exam_title,exam_start,registration_start,result_date "
                "FROM exam_event"
            ).fetchone()
            self.assertEqual(row, (
                "NP:기술거래사", "2026년 기술거래사 등록교육 재시험",
                "2026-11-05", None, None,
            ))
        finally:
            staged.close()
            live.close()


if __name__ == "__main__":
    unittest.main()
