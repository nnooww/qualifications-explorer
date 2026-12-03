"""Q-Net's component dates must stay linked to the matching broad exam."""

from __future__ import annotations

import sqlite3
import unittest

from import_qnet_technical_written_practical_2027 import (
    DATABASE, build_events, source_rows,
)


class QnetWrittenPracticalTests(unittest.TestCase):
    def test_pdf_subjects_and_times(self) -> None:
        rows = source_rows()
        self.assertEqual(len(rows), 120)
        self.assertEqual(sum(row["day"] == "2027-11-06" for row in rows), 57)
        self.assertEqual(sum(row["day"] == "2027-11-14" for row in rows), 63)
        self.assertEqual({row["start_time"] for row in rows}, {"09:30", "13:30"})

    def test_current_name_and_exact_component(self) -> None:
        with sqlite3.connect(DATABASE) as connection:
            events = build_events(connection)
        self.assertEqual(len(events), 120)
        old_name = next(event for event in events
                        if event["qualification_name"] == "임업종묘기사")
        self.assertEqual(old_name["exam_start"], "2027-11-06")
        self.assertEqual(old_name["exam_start_time"], "09:30")
        self.assertEqual(old_name["phase_raw"], "필답형 실기")
        self.assertEqual({event["exam_start"] for event in events},
                         {"2027-11-06", "2027-11-14"})
        self.assertEqual({event["result_date"] for event in events}, {"2027-12-31"})
        self.assertEqual({(event["registration_start"], event["registration_end"])
                          for event in events}, {("2027-09-21", "2027-09-24")})
        for event in events:
            payload = event["raw_payload_json"]
            self.assertEqual(payload.count("registration_source_event_id"), 1)
            self.assertIn("result_date_inference", payload)


if __name__ == "__main__":
    unittest.main()
