"""Exact-registration course pages should replace stale unverified notes."""

from __future__ import annotations

import sys
import unittest
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
import server


class PrivateTop15SourceIdentityTests(unittest.TestCase):
    def test_individual_online_exam_status_uses_exact_course_pages(self) -> None:
        cases = {
            "P:2019-002047": ("nile-edu.net/home/curriculum/info.php?item=611", "2019-002047"),
            "P:2017-001044": ("korea-edu.net/home/curriculum/info.php?item=392", "2017-001044"),
            "P:2017-001040": ("korea-edu.net/home/curriculum/info.php?item=471", "2017-001040"),
        }
        with closing(server.connect()) as connection:
            for identifier, (url_piece, registration) in cases.items():
                detail = server.qualification_detail(connection, identifier)
                self.assertIsNotNone(detail)
                self.assertEqual(detail["qualification"]["registration_number"], registration)
                lookup = detail["qualification"]["schedule_lookup"]
                self.assertEqual(lookup["source_kind"], "official_course_online_exam")
                self.assertEqual(lookup["date_state"], "individual")
                self.assertIn(url_piece, lookup["source_url"])
                self.assertIsNone(detail["qualification"]["next_exam_start"])


if __name__ == "__main__":
    unittest.main()
