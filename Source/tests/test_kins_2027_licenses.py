"""Validate the official KINS notice and linked 2027 licence exam rows."""

import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import import_kins_2027_licenses as kins


class Kins2027Tests(unittest.TestCase):
    def test_pinned_source_and_exact_catalog_links(self):
        rows = kins.official_rows()
        self.assertEqual(len(rows), 9)
        self.assertEqual({row["name"] for row in rows}, kins.EXPECTED_NAMES)
        with sqlite3.connect(kins.DB) as db:
            events = kins.build_events(rows, db)
            stored = db.execute(
                "SELECT qualification_id, phase, exam_start, exam_end "
                "FROM exam_event WHERE source_id=? ORDER BY id",
                (kins.SOURCE_ID,),
            ).fetchall()
        self.assertEqual(len(events), 13)
        self.assertEqual(len(stored), 13)
        self.assertEqual({row[0] for row in stored},
                         {f"NP:{name}" for name in kins.EXPECTED_NAMES})
        self.assertIn(("NP:원자로조종사면허", "written",
                       "2027-02-14", "2027-02-14"), stored)
        self.assertIn(("NP:원자로조종사면허", "practical",
                       "2027-04-26", "2027-06-25"), stored)
        self.assertIn(("NP:방사성동위원소취급자일반면허", "written",
                       "2027-03-28", "2027-03-28"), stored)
        self.assertEqual(sum(row[1] == "practical" for row in stored), 4)

    def test_changed_source_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            changed = Path(folder) / "changed.html"
            changed.write_text("old schedule", encoding="utf-8")
            with patch.object(kins, "HTML", changed):
                with self.assertRaisesRegex(ValueError, "differs"):
                    kins.official_rows()


if __name__ == "__main__":
    unittest.main()
