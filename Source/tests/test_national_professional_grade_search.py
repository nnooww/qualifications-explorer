from __future__ import annotations

import sys
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
import search_index
import server


class NationalProfessionalGradeSearchTests(unittest.TestCase):
    def test_grade_query_finds_correct_seaman_round(self):
        cases = [
            ("1급 항해사", "NP:항해사", "2026-12-02"),
            ("항해사 3급", "NP:항해사", "2026-12-03"),
            ("기관사 4급", "NP:기관사", "2026-12-04"),
            ("산림치유지도사 2급", "NP:산림치유지도사", "2027-01-23"),
        ]
        with closing(server.connect()) as connection, \
                patch.object(server, "date_today", return_value="2026-12-01"):
            for query, identifier, expected_day in cases:
                self.assertEqual(search_index.search_ids(connection, query)[:1], [identifier])
                event = server.next_saved_event(
                    connection, identifier,
                    requested_grade=server.numeric_grade(query),
                )
                self.assertIsNotNone(event)
                self.assertEqual(event["exam_start"], expected_day)

    def test_overlapping_rail_exam_windows_choose_newer_round(self):
        with closing(server.connect()) as connection, \
                patch.object(server, "date_today", return_value="2026-12-01"):
            event = server.next_saved_event(connection, "NP:철도차량운전면허")
        self.assertIsNotNone(event)
        self.assertEqual(event["exam_start"], "2026-11-25")
        self.assertIn("제8차", event["exam_title"])


if __name__ == "__main__":
    unittest.main()
