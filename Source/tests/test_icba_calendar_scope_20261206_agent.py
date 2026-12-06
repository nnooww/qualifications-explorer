"""Classify an exact issuer calendar only for the period actually checked."""

from __future__ import annotations

import sys
import unittest
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
import server


class ICBACalendarScopeTests(unittest.TestCase):
    def test_exact_issuer_calendar_has_bounded_checked_no_date_note(self):
        item = {
            "id": "P:2021-004248",
            "name": "커피바리스타",
            "family": "private",
            "managing_body": "주식회사 국제커피바리스타협회",
            "website": None,
            "has_schedule": False,
        }
        with closing(server.connect()) as connection:
            server.apply_schedule_lookup(connection, item, None, None)
        lookup = item["schedule_lookup"]
        self.assertEqual(lookup["date_state"], "checked_no_date")
        self.assertEqual(lookup["source_kind"], "issuer_calendar")
        self.assertEqual(lookup["calendar_checked_period"], "2026년 12월부터 2027년 12월까지")
        self.assertEqual(lookup["status_label"], "일정 공개 안됨")
        self.assertIn("www.icba.co.kr/default/mp3/mp3_sub2.php", lookup["source_url"])
        self.assertIn("2027년 1월부터 12월", lookup["reason"])
        self.assertIn("시험 미시행 확정이 아니며", lookup["reason"])
        self.assertTrue(lookup["registration_url"].endswith("qulId=86433"))

    def test_other_calendar_source_does_not_inherit_period(self):
        source = {"url": "https://issuer.example/calendar", "note": "다음 시험 확인 전",
                  "kind": "issuer_calendar"}
        self.assertEqual(server.schedule_date_state(
            "unsupported", False, source, qualification_id="P:other"), "unverified")
        self.assertNotIn("calendar_checked_period", source)


if __name__ == "__main__":
    unittest.main()
