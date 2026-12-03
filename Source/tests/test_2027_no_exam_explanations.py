from __future__ import annotations

import sys
import unittest
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
import server
from live_schedule import LookupResult


class PublishedNoExamExplanationTests(unittest.TestCase):
    def test_alternate_year_qnet_exam_explains_missing_date(self):
        item = {
            "id": "QN:T:9537", "name": "소비자전문상담사1급",
            "family": "national_technical", "has_schedule": True,
        }
        result = LookupResult("live", (), "2026-11-25T20:00:00+09:00", None, (2026, 2027))
        with closing(server.connect()) as connection:
            server.apply_schedule_lookup(connection, item, ("9537", "T"), result)
        self.assertEqual(item["schedule_lookup"]["status"], "empty")
        self.assertIn("2027년", item["schedule_lookup"]["reason"])
        self.assertIn("2028년 시행 예정", item["schedule_lookup"]["reason"])
        self.assertIn("moel.go.kr", item["schedule_lookup"]["source_url"])

    def test_announced_abolition_is_not_presented_as_unsearched(self):
        item = {
            "id": "NT:기능사:석공예기능사", "name": "석공예기능사",
            "family": "national_technical", "has_schedule": True,
        }
        result = LookupResult("live", (), "2026-11-25T20:00:00+09:00", None, (2026, 2027))
        with closing(server.connect()) as connection:
            server.apply_schedule_lookup(connection, item, ("6792", "T"), result)
        self.assertIn("2027년", item["schedule_lookup"]["reason"])
        self.assertIn("폐지", item["schedule_lookup"]["reason"])
        self.assertIn("moel.go.kr", item["schedule_lookup"]["source_url"])

    def test_korcham_rolling_exam_does_not_invent_single_date(self):
        item = {
            "id": "LAW2026:15", "name": "컴퓨터활용능력1급",
            "family": "national_technical", "managing_body": None,
            "has_schedule": False,
        }
        with closing(server.connect()) as connection:
            server.apply_schedule_lookup(connection, item, None, None)
        self.assertIsNone(item["next_exam_start"])
        self.assertEqual(item["schedule_lookup"]["status_label"], "지역별 상시검정")
        self.assertIn("license.korcham.net", item["schedule_lookup"]["source_url"])

    def test_heritage_preliminary_window_is_not_an_exact_exam_date(self):
        item = {
            "id": "QN:S:9672", "name": "국가유산수리기능자(대목수)",
            "family": "national_professional", "has_schedule": True,
        }
        result = LookupResult("live", (), "2026-11-25T21:00:00+09:00", None, (2026, 2027))
        with closing(server.connect()) as connection:
            server.apply_schedule_lookup(connection, item, ("9672", "S"), result)
        self.assertEqual(item["next_exam_start"], "2027-04-10")
        self.assertEqual(item["next_exam_end"], "2027-04-20")
        self.assertTrue(item["next_exam_is_preliminary_window"])
        self.assertEqual(item["schedule_lookup"]["date_state"], "preliminary_window")
        self.assertIn("정확한", item["schedule_lookup"]["reason"])


if __name__ == "__main__":
    unittest.main()
