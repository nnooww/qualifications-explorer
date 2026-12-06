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

    def test_source_kind_alone_does_not_prove_new_date_is_unpublished(self):
        source = {"url": "https://example.org/qualification", "note": "공식 안내 확인"}
        for kind in ("issuer_exam_guide", "issuer_course_guide", "issuer_notice",
                     "issuer_recurring_exam_guide", "issuer_member_school_notice",
                     "official_notice", "official_exact_exam",
                     "issuer_schedule_page", "issuer_calendar", "preliminary_window"):
            with self.subTest(kind=kind):
                self.assertEqual(server.schedule_date_state(
                    "unsupported", False, {**source, "kind": kind}), "unverified")

    def test_only_exact_reviewed_qualification_can_be_unpublished(self):
        for identifier in ("NP:응급구조사", "P:2008-0013", "P:2008-0280"):
            with self.subTest(qualification=identifier):
                checked = server.QUALIFICATION_SCHEDULE_SOURCES[identifier]
                self.assertEqual(server.schedule_date_state(
                    "unsupported", False, checked,
                    qualification_id=identifier), "checked_no_date")
        older_notice = server.QUALIFICATION_SCHEDULE_SOURCES["NP:가맹거래사"]
        self.assertEqual(server.schedule_date_state(
            "unsupported", False, older_notice,
            qualification_id="NP:가맹거래사"), "unverified")

    def test_insufficient_publication_evidence_stays_unverified(self):
        identifiers = (
            "P:2020-004060",
            "P:2018-005340",
            "P:2019-000525",
        )
        for identifier in identifiers:
            with self.subTest(qualification=identifier):
                source = server.QUALIFICATION_SCHEDULE_SOURCES[identifier]
                self.assertEqual(server.schedule_date_state(
                    "unsupported", False, source,
                    qualification_id=identifier), "unverified")

    def test_nia_auditor_official_notice_list_has_no_2027_schedule(self):
        identifier = "P:2008-0506"
        source = server.QUALIFICATION_SCHEDULE_SOURCES[identifier]
        self.assertEqual(source["status_label"], "일정 공개 안됨")
        self.assertEqual(server.schedule_date_state(
            "unsupported", False, source,
            qualification_id=identifier), "checked_no_date")

    def test_ged_official_2027_announcement_lists_have_no_exam_date(self):
        for identifier in ("PUBLIC:ged-elementary", "PUBLIC:ged-middle", "PUBLIC:ged-high"):
            with self.subTest(qualification=identifier):
                source = server.QUALIFICATION_SCHEDULE_SOURCES[identifier]
                self.assertEqual(source["status_label"], "일정 공개 안됨")
                self.assertEqual(server.schedule_date_state(
                    "unsupported", False, source,
                    qualification_id=identifier), "checked_no_date")

    def test_court_and_insurance_annual_boards_have_no_2027_date(self):
        for identifier in ("NP:법무사", "NP:보험계리사", "NP:보험중개사", "NP:손해사정사"):
            with self.subTest(qualification=identifier):
                source = server.QUALIFICATION_SCHEDULE_SOURCES[identifier]
                self.assertEqual(source["status_label"], "일정 공개 안됨")
                self.assertEqual(server.schedule_date_state(
                    "unsupported", False, source,
                    qualification_id=identifier), "checked_no_date")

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

    def test_empty_qnet_response_does_not_prove_no_other_official_notice(self):
        item = {"id": "QN:T:unlisted", "name": "표본",
                "family": "national_technical", "has_schedule": False}
        result = LookupResult("live", (), "2026-12-01T10:00:00+09:00", None,
                              (2026, 2027))
        with closing(server.connect()) as connection:
            server.apply_schedule_lookup(connection, item, ("9999", "T"), result)
        self.assertEqual(item["schedule_lookup"]["status"], "empty")
        self.assertEqual(item["schedule_lookup"]["date_state"], "unverified")

    def test_only_reviewed_annual_tables_mark_result_date_unpublished(self):
        for source_id in ("aice-2027-official-notice", "kstqb-2026-2027-annual"):
            with self.subTest(source_id=source_id):
                event = server.event_dict({"source_id": source_id, "exam_start": "2027-01-30"})
                self.assertEqual(event["unpublished_date_fields"], ["result_date"])
        other = server.event_dict({"source_id": "kcg-lifeguard-live-20261125",
                                   "exam_start": "2027-01-30"})
        self.assertEqual(other["unpublished_date_fields"], [])


if __name__ == "__main__":
    unittest.main()
