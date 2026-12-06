"""The 2027 grade-3 abolition must not erase the still-valid 2026 exam."""

from __future__ import annotations

import sys
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
import search_index
import server


class YouthLeaderGrade3EffectiveDateTests(unittest.TestCase):
    def test_december_31_keeps_grade3_and_january_1_removes_it(self):
        with closing(server.connect()) as connection, \
                patch.object(server.LIVE_SCHEDULES, "lookup", return_value=None):
            for day, expected_count, expected_grade in (
                ("2026-12-31", 1, "1, 2, 3급"),
                ("2027-01-01", 0, "1, 2급"),
            ):
                with self.subTest(day=day), \
                        patch.object(search_index, "current_kst_day", return_value=day), \
                        patch.object(server, "date_today", return_value=day):
                    visible = connection.execute(
                        "SELECT COUNT(*) FROM qualification q WHERE q.id='QN:S:9752' "
                        "AND " + search_index.visible_qualification_sql(connection)
                    ).fetchone()[0]
                    self.assertEqual(visible, expected_count)

                    grade3 = server.qualification_detail(connection, "QN:S:9752")
                    if expected_count:
                        self.assertIsNotNone(grade3)
                        self.assertTrue(any(
                            event["exam_start"] == "2026-12-07"
                            for event in grade3["exam_events"]
                        ))
                    else:
                        self.assertIsNone(grade3)

                    common = server.qualification_detail(connection, "NP:청소년지도사")
                    self.assertIsNotNone(common)
                    self.assertEqual(common["qualification"]["grade"], expected_grade)
                    self.assertEqual(common["qualification"]["qualification_category"],
                                     expected_grade)

                    hits = search_index.search_matches(connection, "3급 청소년지도사")
                    identifiers = [hit["id"] for hit in hits]
                    self.assertEqual("QN:S:9752" in identifiers, bool(expected_count))
                    self.assertEqual("NP:청소년지도사" in identifiers, bool(expected_count))

                    current = search_index.search_matches(connection, "청소년지도사")
                    self.assertIn("NP:청소년지도사", [hit["id"] for hit in current])
                    self.assertIn("QN:S:9751", [hit["id"] for hit in current])


if __name__ == "__main__":
    unittest.main()
