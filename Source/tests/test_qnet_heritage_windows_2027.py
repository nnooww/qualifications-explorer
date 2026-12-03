"""Guard the distinction between a published window and an exact exam day."""

from __future__ import annotations

import sqlite3
import sys
import unittest
from pathlib import Path

from import_qnet_heritage_windows_2027 import DB, build_events, verified_sources
from audit_schedule_coverage import future_evidence_ids

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
import server


class HeritageWindowTests(unittest.TestCase):
    def test_official_rounds_map_to_24_distinct_crafts(self):
        with sqlite3.connect(DB) as connection:
            events = build_events(connection, verified_sources())
        self.assertEqual(len(events), 24)
        self.assertEqual(len({event["qualification_id"] for event in events}), 24)
        self.assertEqual(
            [(event["exam_start"], event["exam_end"], event["result_date"]) for event in events[:18]],
            [("2027-04-10", "2027-04-20", "2027-05-26")] * 18,
        )
        self.assertEqual(
            [(event["exam_start"], event["exam_end"], event["result_date"]) for event in events[18:]],
            [("2027-06-24", "2027-07-08", "2027-08-18")] * 6,
        )
        self.assertTrue(all(event["schedule_year_basis"] == "official_preannouncement_window"
                            for event in events))

    def test_live_exact_date_supersedes_preliminary_window(self):
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("CREATE TABLE source_dataset(id TEXT PRIMARY KEY, source_url TEXT)")
            connection.execute(
                "CREATE TABLE exam_event(id TEXT, source_id TEXT, qualification_id TEXT, "
                "exam_start TEXT, exam_end TEXT, phase TEXT, phase_raw TEXT, "
                "exam_title TEXT, round_label TEXT, schedule_year TEXT, "
                "schedule_year_basis TEXT, result_date TEXT)"
            )
            connection.execute(
                "INSERT INTO source_dataset VALUES (?,?)",
                ("qnet-2027-heritage-craft-windows", "https://www.q-net.or.kr/"),
            )
            connection.execute(
                "INSERT INTO exam_event VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                ("window", "qnet-2027-heritage-craft-windows", "QN:S:9674",
                 "2027-04-10", "2027-04-20", "practical_or_oral", "실기 및 면접 시험 기간",
                 "사전공고 시험 기간", "제1회", "2027", "official_preannouncement_window",
                 "2027-05-26"),
            )
            item = {"id": "QN:S:9674", "family": "national_professional",
                    "name": "국가유산수리기능자(가공석공)", "has_schedule": True}
            server.apply_schedule_lookup(connection, item, None, None)
            self.assertEqual(item["next_exam_start"], "2027-04-10")
            self.assertTrue(item["next_exam_is_preliminary_window"])
            self.assertEqual(item["schedule_lookup"]["date_state"], "preliminary_window")
            self.assertIn("정확한 시험일", item["schedule_lookup"]["reason"])

            unrelated_live = server.LookupResult(
                status="live", events=({
                    "exam_start": "2027-05-01", "exam_end": "2027-05-01",
                    "phase": "practical_or_oral", "schedule_year": "2027",
                    "round_label": "별도 회차", "exam_title": "확정 실기",
                },), checked_at_kst="2026-12-01T19:00:00+09:00",
                reason=None, years=(2027,),
            )
            server.apply_schedule_lookup(connection, item, ("9674", "S"), unrelated_live)
            self.assertEqual(item["next_exam_start"], "2027-05-01")
            self.assertFalse(item["next_exam_is_preliminary_window"])
            self.assertEqual(item["schedule_lookup"]["date_state"], "dated")

            live = server.LookupResult(
                status="live", events=({
                    "exam_start": "2027-04-15", "exam_end": "2027-04-15",
                    "phase": "practical_or_oral", "schedule_year": "2027",
                    "round_label": "제1회", "exam_title": "확정 실기 및 면접",
                },), checked_at_kst="2026-12-01T19:00:00+09:00",
                reason=None, years=(2027,),
            )
            server.apply_schedule_lookup(connection, item, ("9674", "S"), live)
            self.assertEqual(item["next_exam_start"], "2027-04-15")
            self.assertFalse(item["next_exam_is_preliminary_window"])
            self.assertEqual(item["schedule_lookup"]["status"], "live")
        finally:
            connection.close()

    def test_coverage_keeps_windows_out_of_exact_day_count(self):
        connection = sqlite3.connect(":memory:")
        try:
            connection.execute(
                "CREATE TABLE exam_event(qualification_id TEXT, source_id TEXT, "
                "schedule_year_basis TEXT, phase_raw TEXT, exam_start TEXT, "
                "exam_end TEXT, result_date TEXT)"
            )
            connection.executemany(
                "INSERT INTO exam_event VALUES (?,?,?,?,?,?,?)", [
                    ("window_only", "heritage", "official_preannouncement_window",
                     "실기 및 면접 시험 기간", "2027-04-10", "2027-04-20", "2027-05-26"),
                    ("umbrella", "qnet-2027-professional-preannouncement",
                     "official_preannouncement", "종목별 분산 시행기간",
                     "2027-04-10", "2027-04-20", "2027-05-26"),
                    ("exact", "official", "official_annual_schedule", "필기",
                     "2027-04-15", "2027-04-15", "2027-05-26"),
                    ("both", "heritage", "official_preannouncement_window",
                     "실기 및 면접 시험 기간", "2027-04-10", "2027-04-20", "2027-05-26"),
                    ("both", "official", "official_exact_exam", "실기",
                     "2027-04-15", "2027-04-15", "2027-05-26"),
                ],
            )
            exact, preliminary_only = future_evidence_ids(connection, "2026-12-01")
            self.assertEqual(exact, {"exact", "both"})
            self.assertEqual(preliminary_only, {"window_only", "umbrella"})
        finally:
            connection.close()


if __name__ == "__main__":
    unittest.main()
