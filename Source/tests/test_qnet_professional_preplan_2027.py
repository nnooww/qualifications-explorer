"""Checks for the merged cells and exceptions in Q-Net's 2027 HWP table."""

from __future__ import annotations

import sqlite3
import unittest

from import_qnet_professional_preplan_2027 import (
    DATABASE, build_events, interval, source_rows, stage_specs,
)


class QnetProfessionalPreplanTests(unittest.TestCase):
    def test_shared_rows_and_three_stage_exams(self) -> None:
        rows = source_rows()
        self.assertEqual(interval("26.12.7 ~12.11"),
                         ("2026-12-07", "2026-12-11"))
        self.assertEqual(interval(rows["검량사"][0][1][5]), ("2027-05-29", "2027-05-29"))
        labor = stage_specs("공인노무사", rows["공인노무사"], rows)
        self.assertEqual([item["stage"] for item in labor], ["1차", "2차", "3차"])
        self.assertEqual(interval(labor[-1]["exam"]), ("2027-11-26", "2027-11-26"))
        self.assertEqual(stage_specs("경비지도사", rows["경비지도사"], rows)[0]["stage"],
                         "1,2차 동시")
        for name in ("산업안전지도사", "산업보건지도사"):
            self.assertEqual(
                [item["stage"] for item in stage_specs(name, rows[name], rows)],
                ["1차", "2차", "3차"],
            )

    def test_2028_final_result_and_no_heritage_specialty_dates(self) -> None:
        with sqlite3.connect(DATABASE) as connection:
            events, _ = build_events(connection)
        youth = [event for event in events if event["qualification_id"] == "NP:청소년상담사"]
        self.assertEqual(next(event["result_date"] for event in youth
                              if "2차" in event["round_label"]), "2028-03-29")
        heritage = [event for event in events if event["qualification_name"].startswith(
            "국가유산수리기능자")]
        self.assertEqual({event["qualification_id"] for event in heritage},
                         {"NP:국가유산수리기능자"})


if __name__ == "__main__":
    unittest.main()
