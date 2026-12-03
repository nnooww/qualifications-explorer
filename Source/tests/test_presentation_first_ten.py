"""Data gate for the first ten cards shown in the presentation catalog."""

from __future__ import annotations

import hashlib
import sys
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlparse


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
import server


PRESENTATION_DAY = "2026-12-03"
NEW_PROFESSIONAL_OVERVIEWS = {
    "NP:사회복지사", "NP:공인회계사", "NP:유통관리사", "NP:동물보건사",
}


def displayed_future_events(events: list[dict]) -> list[dict]:
    """Match the detail view's default first eight upcoming event cards."""
    def past(event: dict) -> bool:
        last = event.get("exam_end") or event.get("exam_start") or event.get("registration_end")
        return bool(last) and last < PRESENTATION_DAY

    upcoming = [event for event in events if not past(event)]
    upcoming.sort(key=lambda event: (
        0 if (event.get("exam_start") or event.get("registration_start") or "")
             > PRESENTATION_DAY else 1,
        event.get("exam_start") or event.get("registration_start") or "9999-12-31",
    ))
    return upcoming[:8]


class PresentationFirstTenTests(unittest.TestCase):
    def assert_complete_first_ten(self, family: str) -> None:
        with patch.object(server, "date_today", return_value=PRESENTATION_DAY), \
                patch.object(server.LIVE_SCHEDULES, "lookup", return_value=None), \
                patch.object(server.LIVE_SCHEDULES, "lookup_search", return_value=None), \
                closing(server.connect()) as connection:
            page = server.qualifications(connection, {"family": [family], "limit": ["10"]})
            self.assertEqual(len(page["items"]), 10, family)
            expected = {
                "national_technical": server.FEATURED_QUALIFICATION_IDS[:10],
                "national_professional": server.FEATURED_QUALIFICATION_IDS[10:20],
            }.get(family)
            if expected:
                self.assertEqual([item["id"] for item in page["items"]], list(expected))

            for card in page["items"]:
                with self.subTest(family=family, name=card["name"]):
                    self.assertTrue(card["name"].strip())
                    self.assertTrue((card.get("managing_body") or "").strip())
                    self.assertTrue(card.get("qualification_category") or card.get("field_name")
                                    or card.get("ministry"))
                    self.assertTrue(card.get("next_exam_start"))
                    self.assertGreaterEqual(card["next_exam_start"], PRESENTATION_DAY)
                    self.assertTrue(card.get("has_schedule"))
                    self.assertIn(card["schedule_lookup"]["status"], {"stored", "live"})

                    detail = server.qualification_detail(connection, card["id"])
                    self.assertIsNotNone(detail)
                    self.assertEqual(detail["qualification"]["id"], card["id"])
                    self.assertTrue((detail["qualification"].get("overview") or "").strip())
                    self.assertTrue(detail["sources"])
                    if card["id"] in NEW_PROFESSIONAL_OVERVIEWS:
                        evidence = connection.execute(
                            "SELECT source_url, overview_sha256 "
                            "FROM qualification_overview_evidence WHERE qualification_id=?",
                            (card["id"],),
                        ).fetchone()
                        self.assertIsNotNone(evidence)
                        digest = hashlib.sha256(
                            detail["qualification"]["overview"].encode("utf-8")
                        ).hexdigest()
                        self.assertEqual(evidence["overview_sha256"], digest)
                        self.assertIn(evidence["source_url"],
                                      {source["source_url"] for source in detail["sources"]})
                    shown = displayed_future_events(detail["exam_events"])
                    self.assertTrue(shown, "no visible future event cards")
                    self.assertIn(card["next_exam_start"],
                                  {event["exam_start"] for event in shown})

                    for event in shown:
                        with self.subTest(event=event["id"]):
                            for field in ("registration_start", "registration_end",
                                          "exam_start", "exam_end", "result_date"):
                                self.assertTrue(event.get(field), f"{field} missing")
                            self.assertLessEqual(event["registration_start"],
                                                 event["registration_end"])
                            self.assertLessEqual(event["exam_start"], event["exam_end"])
                            self.assertGreaterEqual(event["result_date"], event["exam_start"])
                            self.assertFalse(event["needs_review"])
                            source = urlparse(event["source_url"])
                            self.assertIn(source.scheme, {"http", "https"})
                            self.assertTrue(source.netloc)

    def test_national_technical_first_ten(self) -> None:
        self.assert_complete_first_ten("national_technical")

    def test_all_first_ten(self) -> None:
        self.assert_complete_first_ten("all")

    def test_national_professional_first_ten(self) -> None:
        self.assert_complete_first_ten("national_professional")

    def test_private_first_ten(self) -> None:
        self.assert_complete_first_ten("private")


if __name__ == "__main__":
    unittest.main()
