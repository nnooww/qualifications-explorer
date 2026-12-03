"""Verify current Q-Net interview periods for two youth credentials."""

import sqlite3
import unittest

import import_qnet_youth_2026_interviews as youth


class QnetYouth2026InterviewTests(unittest.TestCase):
    def test_official_pages_have_two_distinct_interview_periods(self):
        rows = [youth.official_row(spec) for spec in youth.SPECS]
        self.assertEqual([(row["name"], row["exam_start"], row["exam_end"])
                          for row in rows], [
            ("청소년상담사", "2026-11-30", "2026-12-05"),
            ("청소년지도사", "2026-12-07", "2026-12-12"),
        ])

    def test_saved_events_are_linked_to_national_credentials(self):
        with sqlite3.connect(youth.ROOT / "catalog.sqlite3") as connection:
            actual = connection.execute(
                "SELECT qualification_id, exam_start, exam_end, phase FROM exam_event "
                "WHERE source_id IN (?,?) ORDER BY qualification_id",
                tuple(spec["source_id"] for spec in youth.SPECS),
            ).fetchall()
        self.assertEqual(actual, [
            ("NP:청소년상담사", "2026-11-30", "2026-12-05", "practical_or_oral"),
            ("NP:청소년지도사", "2026-12-07", "2026-12-12", "practical_or_oral"),
        ])


if __name__ == "__main__":
    unittest.main()
