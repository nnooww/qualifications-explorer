from __future__ import annotations

import sqlite3
import unittest
from pathlib import Path

import import_kdima_dental_2026_winter as dental
from enrich_kdima_dental_dec2026 import NOTICE as DECEMBER_NOTICE


ROOT = Path(__file__).resolve().parents[1]


class KdimaDental2026WinterTests(unittest.TestCase):
    def test_pinned_image_has_four_grade_specific_future_stages(self):
        rows = dental.official_rows()
        self.assertEqual(len(rows), 4)
        self.assertEqual(
            [(row["grade"], row["phase_raw"], row["exam_date"]) for row in rows],
            [("3급", "3급 필기", "2026-12-20"),
             ("2급", "2급 필기", "2026-12-20"),
             ("1급", "1급 서술", "2026-12-20"),
             ("2급", "2급 실기", "2027-01-17")],
        )

    def test_saved_events_keep_grade_and_issuer_identity(self):
        with sqlite3.connect(ROOT / "catalog.sqlite3") as connection:
            identity = dental.catalog_identity(connection)
            rows = connection.execute(
                "SELECT qualification_id, exam_title, phase, exam_start, source_record_url "
                "FROM exam_event WHERE source_id=? ORDER BY source_row", (dental.SOURCE_ID,),
            ).fetchall()
        self.assertEqual(identity["id"], dental.QUALIFICATION_ID)
        self.assertEqual(len(rows), 4)
        self.assertTrue(all(row[0] == dental.QUALIFICATION_ID for row in rows))
        self.assertEqual([row[4] for row in rows],
                         [DECEMBER_NOTICE] * 3 + [dental.SOURCE_URL])
        self.assertEqual([(row[2], row[3]) for row in rows],
                         [("written", "2026-12-20"), ("written", "2026-12-20"),
                          ("written", "2026-12-20"), ("practical", "2027-01-17")])
        for title, grade in zip((row[1] for row in rows), ("3급", "2급", "1급", "2급")):
            self.assertIn(grade, title)


if __name__ == "__main__":
    unittest.main()
