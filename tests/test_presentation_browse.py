"""The landing lists and detail view should lead with usable future dates."""

import sys
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from import_kbi_2027 import API_URL, SOURCE_ID, SOURCE_URL

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
import server


class PresentationBrowseTests(unittest.TestCase):
    def test_default_private_list_leads_with_known_exams(self):
        with closing(server.connect()) as connection, \
                patch.object(server, "date_today", return_value="2026-12-01"):
            page = server.qualifications(connection, {"family": ["private"], "limit": ["15"]})
        self.assertEqual(page["items"][0]["name"], "정보기술자격(ITQ)")
        self.assertTrue(all(item["next_exam_start"] for item in page["items"]))
        self.assertEqual(len({item["id"] for item in page["items"]}), len(page["items"]))

    def test_default_all_list_leads_with_known_exams(self):
        with closing(server.connect()) as connection, \
                patch.object(server, "date_today", return_value="2026-12-01"):
            page = server.qualifications(connection, {"limit": ["15"]})
        self.assertTrue(all(item["next_exam_start"] for item in page["items"]))

    def test_programming_detail_lists_next_start_before_ongoing_period(self):
        with closing(server.connect()) as connection, \
                patch.object(server, "date_today", return_value="2026-12-01"), \
                patch.object(server.LIVE_SCHEDULES, "lookup", return_value=None):
            detail = server.qualification_detail(connection, "NT:기능사:프로그래밍기능사")
        self.assertEqual(detail["exam_events"][0]["exam_start"], "2027-01-19")
        self.assertEqual(detail["qualification"]["next_exam_start"], "2027-01-19")

    def test_kbi_citation_opens_schedule_page_and_preserves_raw_feed(self):
        self.assertNotEqual(SOURCE_URL, API_URL)
        with closing(server.connect()) as connection:
            source = connection.execute(
                "SELECT source_url, raw_path, raw_row_count FROM source_dataset WHERE id=?",
                (SOURCE_ID,),
            ).fetchone()
        self.assertEqual(source["source_url"], SOURCE_URL)
        self.assertEqual(source["raw_row_count"], 33)
        self.assertTrue(source["raw_path"].endswith(".json"))


if __name__ == "__main__":
    unittest.main()
