"""Check the official CTCE ADT result correction on an isolated catalog copy."""

from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from import_ctce_adt_2026_result_agent import (  # noqa: E402
    EVENT_ID,
    EXPERT_EVENT_ID,
    NOTICE_URL,
    SOURCE_URL,
    import_result,
    official_expert_notice,
    official_schedule,
)


def backup_catalog(target: Path) -> sqlite3.Connection:
    source = sqlite3.connect(f"file:{ROOT / 'catalog.sqlite3'}?mode=ro", uri=True)
    connection = sqlite3.connect(target)
    try:
        source.backup(connection)
    finally:
        source.close()
    return connection


class CtceAdtResultTests(unittest.TestCase):
    def test_official_annual_row_has_exact_result_date(self) -> None:
        official_expert_notice()
        self.assertEqual(official_schedule(), {
            "registration_start": "2026-11-16",
            "registration_end": "2026-11-23",
            "exam_start": "2026-12-19",
            "result_date": "2027-01-08",
        })

    def test_import_isolated_catalog_and_repeat(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            with closing(backup_catalog(Path(temp_dir) / "catalog.sqlite3")) as connection:
                before = connection.execute(
                    "SELECT result_date,source_record_url FROM exam_event WHERE id=?", (EVENT_ID,)
                ).fetchone()
                self.assertIsNotNone(before)
                self.assertIn(before[0], (None, "2027-01-08"))
                self.assertEqual(import_result(connection), 2)
                self.assertEqual(import_result(connection), 2)
                after = connection.execute(
                    "SELECT exam_title,result_date,source_record_url,raw_payload_json "
                    "FROM exam_event WHERE id=?",
                    (EVENT_ID,),
                ).fetchone()
                self.assertIn("1급, 2급, 3급", after[0])
                self.assertNotIn("전문가", after[0])
                self.assertEqual(after[1], "2027-01-08")
                self.assertEqual(after[2], SOURCE_URL)
                self.assertEqual(json.loads(after[3])["result_source_url"], SOURCE_URL)
                expert = connection.execute(
                    "SELECT exam_title,registration_start,registration_end,exam_start,"
                    "result_date,source_record_url FROM exam_event WHERE id=?",
                    (EXPERT_EVENT_ID,),
                ).fetchone()
                self.assertIn("전문가", expert[0])
                self.assertEqual(expert[1:4], ("2026-11-16", "2026-11-23", "2026-12-19"))
                self.assertIsNone(expert[4])
                self.assertEqual(expert[5], NOTICE_URL)

    def test_rejects_changed_pqi_registration(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            with closing(backup_catalog(Path(temp_dir) / "catalog.sqlite3")) as connection:
                connection.execute(
                    "UPDATE qualification SET registration_number='wrong' WHERE id='P:2016-005354'"
                )
                connection.commit()
                with self.assertRaisesRegex(ValueError, "PQI identity"):
                    import_result(connection)


if __name__ == "__main__":
    unittest.main()
