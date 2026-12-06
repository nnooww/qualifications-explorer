"""Check the issuer's changed TOPAS sessions against the saved current list."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from import_topas_live_20261206 import current_rows


class TopasCurrentListTests(unittest.TestCase):
    def test_pinned_live_list_has_exactly_35_current_courses(self):
        rows = current_rows()
        self.assertEqual(len(rows), 35)
        self.assertEqual(len({row["course_id"] for row in rows}), 35)
        self.assertTrue(all(row["registration_start"] and row["registration_end"] for row in rows))

    def test_rescheduled_and_disappeared_courses_are_reflected(self):
        rows = {row["course_id"]: row for row in current_rows()}
        self.assertNotIn("B026126112406", rows)
        for course_id, exam_start in {
            "B026126111202": "2026-12-15",
            "B026126111203": "2026-12-16",
            "B026126111204": "2026-12-16",
            "B026326111801": "2026-12-21",
        }.items():
            with self.subTest(course_id=course_id):
                self.assertEqual(rows[course_id]["exam_start"], exam_start)
                self.assertEqual(rows[course_id]["registration_end"], exam_start)
        self.assertIn("B026226113003", rows)
        self.assertIn("B026126113005", rows)


if __name__ == "__main__":
    unittest.main()
