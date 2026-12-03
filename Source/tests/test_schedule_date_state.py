"""A missing saved date must not imply that an official exam notice was checked."""

from __future__ import annotations

import sys
import unittest
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
import server
from live_schedule import LookupResult


class ScheduleDateStateTests(unittest.TestCase):
    def test_unchecked_private_qualification_and_pqi_link_remain_unverified(self):
        rows = (
            {"id": "P:unlisted", "name": "표본", "family": "private",
             "managing_body": "확인되지 않은 기관", "website": None, "has_schedule": False},
            {"id": "P:2013-1873", "name": "골프지도사", "family": "private",
             "managing_body": "명지대학교", "website": "https://www.mju.ac.kr",
             "has_schedule": False},
        )
        with closing(server.connect()) as connection:
            for item in rows:
                with self.subTest(qualification=item["id"]):
                    server.apply_schedule_lookup(connection, item, None, None)
                    self.assertIsNone(item["next_exam_start"])
                    self.assertEqual(item["schedule_lookup"]["date_state"], "unverified")
        self.assertEqual(rows[1]["schedule_lookup"]["source_kind"], "pqi_registration")

    def test_issuer_level_guide_does_not_verify_every_qualification(self):
        item = {"id": "P:unlisted", "name": "표본", "family": "private",
                "managing_body": "(주)한국교육검정원", "website": "https://www.kefe.co.kr",
                "has_schedule": False}
        with closing(server.connect()) as connection:
            server.apply_schedule_lookup(connection, item, None, None)
        self.assertEqual(item["schedule_lookup"]["source_kind"], "issuer_exam_guide")
        self.assertEqual(item["schedule_lookup"]["date_state"], "unverified")

    def test_exam_guides_and_old_notices_do_not_prove_new_date_is_unpublished(self):
        source = {"url": "https://example.org/qualification", "note": "공식 안내 확인"}
        for kind in ("issuer_exam_guide", "issuer_course_guide", "issuer_notice",
                     "issuer_recurring_exam_guide", "issuer_member_school_notice"):
            with self.subTest(kind=kind):
                self.assertEqual(server.schedule_date_state(
                    "unsupported", False, {**source, "kind": kind}), "unverified")
        for kind in ("official_notice", "official_exact_exam",
                     "issuer_schedule_page", "issuer_calendar", "preliminary_window"):
            with self.subTest(kind=kind):
                self.assertEqual(server.schedule_date_state(
                    "unsupported", False, {**source, "kind": kind}), "checked_no_date")

    def test_computer_qualifications_use_rolling_exam_state(self):
        cases = (("LAW2026:14", "워드프로세서"),
                 ("LAW2026:15", "컴퓨터활용능력1급"),
                 ("LAW2026:16", "컴퓨터활용능력2급"))
        with closing(server.connect()) as connection:
            for identifier, name in cases:
                with self.subTest(name=name):
                    item = {"id": identifier, "name": name,
                            "family": "national_technical", "managing_body": None,
                            "has_schedule": False}
                    server.apply_schedule_lookup(connection, item, None, None)
                    lookup = item["schedule_lookup"]
                    self.assertIsNone(item["next_exam_start"])
                    self.assertEqual(lookup["date_state"], "rolling")
                    self.assertEqual(lookup["status_label"], "지역별 상시검정")
                    self.assertIn("license.korcham.net", lookup["source_url"])

    def test_exact_private_course_and_national_notice_are_checked(self):
        cases = (
            ({"id": "P:2022-005386", "name": "표본", "family": "private",
              "managing_body": "표본", "website": None, "has_schedule": False},
             "individual"),
            ({"id": "NP:응급구조사", "name": "응급구조사",
              "family": "national_professional", "managing_body": None,
              "has_schedule": False}, "checked_no_date"),
        )
        with closing(server.connect()) as connection:
            for item, expected in cases:
                with self.subTest(qualification=item["id"]):
                    server.apply_schedule_lookup(connection, item, None, None)
                    self.assertEqual(item["schedule_lookup"]["date_state"], expected)

    def test_validated_empty_qnet_response_is_checked(self):
        item = {"id": "QN:T:unlisted", "name": "표본",
                "family": "national_technical", "has_schedule": False}
        result = LookupResult("live", (), "2026-12-01T10:00:00+09:00", None,
                              (2026, 2027))
        with closing(server.connect()) as connection:
            server.apply_schedule_lookup(connection, item, ("9999", "T"), result)
        self.assertEqual(item["schedule_lookup"]["status"], "empty")
        self.assertEqual(item["schedule_lookup"]["date_state"], "checked_no_date")


if __name__ == "__main__":
    unittest.main()
