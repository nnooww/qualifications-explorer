"""Verify the pinned official lawyer plan and its imported exam window."""

import hashlib
import sqlite3
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from import_moj_lawyer_2027 import DB, HWP, HWP_SHA256, SOURCE_ID, official_record


class Lawyer2027Tests(unittest.TestCase):
    def test_pinned_official_hwp_and_catalog_event(self):
        self.assertEqual(hashlib.sha256(HWP.read_bytes()).hexdigest(), HWP_SHA256)
        record = official_record()
        self.assertEqual(record["rest_date"], "2027-01-14")
        with sqlite3.connect(DB) as connection:
            source = connection.execute(
                "SELECT sha256,raw_row_count FROM source_dataset WHERE id=?",
                (SOURCE_ID,),
            ).fetchone()
            rows = connection.execute(
                "SELECT qualification_id,phase,registration_start,registration_end,"
                "exam_start,exam_end,result_date,exam_date_raw FROM exam_event "
                "WHERE source_id=?", (SOURCE_ID,),
            ).fetchall()
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertEqual(source, (HWP_SHA256, 2))
        self.assertEqual(rows, [
            ("NP:변호사", "written", "2026-10-07", "2026-10-13",
             "2027-01-12", "2027-01-13", None, record["exam_date_raw"]),
            ("NP:변호사", "written", "2026-10-07", "2026-10-13",
             "2027-01-15", "2027-01-16", None, record["exam_date_raw"]),
        ])


if __name__ == "__main__":
    unittest.main()
