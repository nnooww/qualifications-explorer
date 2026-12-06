"""Check why a 기술거래사 exam event cannot yet be imported."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import audit_technical_trader_held_20261206_agent as auditor  # noqa: E402


class TechnicalTraderHoldTests(unittest.TestCase):
    def test_official_count_and_exam_calendar_scope(self):
        finding = auditor.validate()
        self.assertEqual(finding["cumulative_registrants_as_of_2025_12"], 7722)
        self.assertTrue(finding["cumulative_count_directly_stated"])
        self.assertFalse(finding["main_exam_date_exactly_published_in_calendar"])
        self.assertIn("오프라인 교육 다음 주", finding["main_exam_calendar_entry"])
        self.assertTrue(finding["retest_is_not_first_time_exam"])
        self.assertEqual(finding["eligible_main_exam_events"], 0)
        self.assertEqual(finding["eligible_retest_events"], 1)

    def test_future_note_does_not_treat_registration_as_exam(self):
        note = json.loads(
            (ROOT / "source_note_technical_trader_2027_unpublished_20261206_agent.json")
            .read_text(encoding="utf-8")
        )["by_qualification"][auditor.QID]
        self.assertEqual(note["status_label"], "일정 공개 안됨")
        self.assertIn("2027년 1월 4일은 2026년 교육생 등록일", note["note"])


if __name__ == "__main__":
    unittest.main()
