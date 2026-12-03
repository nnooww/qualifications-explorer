"""Check the pinned official caregiver schedule and its imported periods."""

import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import import_kuksiwon_caregiver_2027 as caregiver


class Caregiver2027Tests(unittest.TestCase):
    def test_official_hwp_periods_match_catalog(self):
        record = caregiver.official_record()
        self.assertEqual(
            [(row["exam_start"], row["exam_end"]) for row in record["windows"]],
            [("2027-01-18", "2027-01-28"), ("2027-02-01", "2027-02-25")],
        )
        with sqlite3.connect(caregiver.DB) as db:
            saved = db.execute(
                "SELECT qualification_id, exam_start, exam_end, exam_title "
                "FROM exam_event WHERE source_id=? ORDER BY exam_start",
                (caregiver.SOURCE_ID,),
            ).fetchall()
        self.assertEqual(len(saved), 2)
        self.assertTrue(all(row[0] == caregiver.QUALIFICATION_ID for row in saved))
        self.assertEqual([(row[1], row[2]) for row in saved],
                         [("2027-01-18", "2027-01-28"),
                          ("2027-02-01", "2027-02-25")])
        self.assertTrue(all("센터별 날짜 상이" in row[3] for row in saved))

    def test_changed_hwp_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            changed = Path(folder) / "changed.hwp"
            changed.write_bytes(b"old schedule")
            with patch.object(caregiver, "HWP", changed):
                with self.assertRaisesRegex(ValueError, "differs"):
                    caregiver.official_record()


if __name__ == "__main__":
    unittest.main()
