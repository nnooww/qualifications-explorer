"""Presentation pages show published registration, exam and result dates."""

from __future__ import annotations

import sys
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
import server


class FirstThreePagesCompleteTests(unittest.TestCase):
    def test_browse_pages_prioritize_complete_future_schedules(self) -> None:
        with patch.object(server, "date_today", return_value="2026-12-03"), \
                patch.object(server.LIVE_SCHEDULES, "lookup", return_value=None), \
                closing(server.connect()) as connection:
            for family in ("all", "national_technical", "national_professional", "private"):
                with self.subTest(family=family):
                    items = [item for page in (1, 2, 3) for item in
                             server.qualifications(connection, {
                                 "family": [family], "page": [str(page)], "limit": ["15"],
                             })["items"]]
                    self.assertEqual(len(items), 45)
                    self.assertEqual(len({item["id"] for item in items}), 45)
                    for item in items:
                        self.assertTrue(item["next_exam_start"], item["id"])
                        detail = server.qualification_detail(connection, item["id"])
                        future = [event for event in detail["exam_events"]
                                  if (event.get("exam_start") or "") >= "2026-12-03"
                                  and event.get("schedule_year_basis")
                                  != "official_preannouncement_window"]
                        self.assertTrue(future, item["id"])
                        for event in future:
                            for field in ("registration_start", "registration_end",
                                          "exam_start", "result_date", "source_url"):
                                self.assertTrue(event.get(field),
                                                f"{item['id']} {event['id']} {field}")


if __name__ == "__main__":
    unittest.main()
