"""Check the public exams against the published dates saved for the demo."""

from __future__ import annotations

import sys
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlparse


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
import server


EXPECTED_PUBLIC_IDS = {
    "PUBLIC:psat", "PUBLIC:history-exam", "PUBLIC:topik",
    "PUBLIC:kiip-midterm", "PUBLIC:kiip-permanent", "PUBLIC:kiip-naturalization",
    "PUBLIC:ged-elementary", "PUBLIC:ged-middle", "PUBLIC:ged-high", "PUBLIC:csat",
    "PUBLIC:civil-service-7", "PUBLIC:civil-service-9",
    "PUBLIC:civil-service-5-admin", "PUBLIC:civil-service-5-tech",
    "PUBLIC:diplomat-candidate",
}
GED_IDS = {identifier for identifier in EXPECTED_PUBLIC_IDS if identifier.startswith("PUBLIC:ged-")}


class PresentationPublicExamTests(unittest.TestCase):
    def test_public_exams_have_honest_dates_and_sources(self) -> None:
        with patch.object(server, "date_today", return_value="2026-12-03"), \
                patch.object(server.LIVE_SCHEDULES, "lookup", return_value=None), \
                closing(server.connect()) as connection:
            page = server.qualifications(
                connection, {"family": ["public_certification"], "limit": ["15"]}
            )
            self.assertEqual(page["total"], 15)
            self.assertEqual({item["id"] for item in page["items"]}, EXPECTED_PUBLIC_IDS)
            for item in page["items"]:
                with self.subTest(name=item["name"]):
                    self.assertTrue(item["name"].strip())
                    self.assertTrue((item["managing_body"] or "").strip())
                    self.assertTrue(item["qualification_category"])
                    detail = server.qualification_detail(connection, item["id"])
                    self.assertTrue((detail["qualification"]["overview"] or "").strip())
                    self.assertTrue(any(urlparse(source["source_url"]).netloc
                                        for source in detail["sources"]))
                    if item["id"] in GED_IDS:
                        self.assertFalse(item["next_exam_start"])
                        self.assertEqual(item["schedule_lookup"]["date_state"], "checked_no_date")
                        self.assertEqual(item["schedule_lookup"]["status_label"], "아직 일정 공개 안됨")
                        self.assertFalse(detail["exam_events"])
                        self.assertTrue(item["schedule_lookup"]["source_url"])
                    else:
                        self.assertTrue(item["next_exam_start"])
                        self.assertTrue(any(event["exam_start"] == item["next_exam_start"]
                                            and urlparse(event["source_url"]).netloc
                                            and not event["needs_review"]
                                            for event in detail["exam_events"]))

    def test_history_correction_and_csat_partial_announcement(self) -> None:
        with closing(server.connect()) as connection:
            history = connection.execute(
                "SELECT exam_title,registration_start,registration_end,result_date "
                "FROM exam_event WHERE qualification_id='PUBLIC:history-exam' "
                "ORDER BY exam_start"
            ).fetchall()
            round_85 = next(row for row in history if "85" in row["exam_title"])
            self.assertEqual((round_85["registration_start"], round_85["registration_end"]),
                             ("2027-09-06", "2027-09-13"))
            self.assertTrue(all(row["result_date"] is None for row in history))
            csat = connection.execute(
                "SELECT registration_start,registration_end,exam_start,result_date "
                "FROM exam_event WHERE qualification_id='PUBLIC:csat'"
            ).fetchone()
            self.assertIsNone(csat["registration_start"])
            self.assertIsNone(csat["registration_end"])
            self.assertEqual((csat["exam_start"], csat["result_date"]),
                             ("2027-11-18", "2027-12-10"))

    def test_cbt_timetable_keeps_midterm_and_naturalization_apart(self) -> None:
        with closing(server.connect()) as connection:
            rows = connection.execute(
                "SELECT qualification_id,exam_start,result_date,exam_location "
                "FROM exam_event WHERE source_id='public-2026-kiip-cbt-26'"
            ).fetchall()
        self.assertEqual({tuple(row) for row in rows}, {
            ("PUBLIC:kiip-midterm", "2026-12-14", "2026-12-16", "서울, 대전, 광명"),
            ("PUBLIC:kiip-midterm", "2026-12-18", "2026-12-22", "서울, 대전, 광명"),
            ("PUBLIC:kiip-midterm", "2026-12-21", "2026-12-23", "서울, 대전, 광명"),
            ("PUBLIC:kiip-naturalization", "2026-12-17", "2026-12-21", "서울, 광명"),
            ("PUBLIC:kiip-naturalization", "2026-12-24", "2026-12-29", "서울, 광명"),
        })


if __name__ == "__main__":
    unittest.main()
