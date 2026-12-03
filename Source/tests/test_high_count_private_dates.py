"""Guard newly extracted issuer dates and their qualification mappings."""

import unittest

from import_hanja_daehan_2026_fall import official_row as hanja_row
from import_hanja_daehan_2026_fall import build_event as hanja_event
from import_icqa_2026_december import official_rows as icqa_rows
from import_icqa_2026_december import build_event as icqa_event
from import_korcham_trade_2026_fall import official_row as trade_row
from import_korcham_trade_2026_fall import build_event as trade_event
from import_kofia_2026_winter import SPECS as KOFIA_SPECS
from import_kofia_2026_winter import official_row as kofia_row
from import_kofia_2026_winter import build_event as kofia_event
from import_aice_2026_winter import official_rows as aice_rows


class HighCountPrivateDateTests(unittest.TestCase):
    def test_hanja_final_2026_round(self):
        row = hanja_row()
        event = hanja_event(row, {"name": "한자급수자격검정", "id": "P:2008-0255"})
        self.assertEqual((event["exam_start"], event["result_date"]),
                         ("2026-11-28", "2026-12-21"))
        self.assertEqual(event["qualification_id"], "P:2008-0255")

    def test_trade_english_final_2026_day(self):
        row = trade_row()
        event = trade_event(row, {"name": "무역영어", "id": "P:2008-0218"})
        self.assertEqual(event["exam_start"], "2026-11-29")
        self.assertEqual(event["qualification_id"], "P:2008-0218")
        self.assertIsNone(event["registration_start"])

    def test_icqa_four_distinct_exams(self):
        rows = icqa_rows()
        events = [icqa_event(row) for row in rows]
        self.assertEqual(len({event["qualification_id"] for event in events}), 4)
        self.assertEqual({event["exam_start"] for event in events}, {"2026-12-06"})
        self.assertEqual({event["result_date"] for event in events}, {"2026-12-15"})
        network = next(event for event in events
                       if event["qualification_id"] == "P:2008-0212")
        self.assertEqual(network["phase"], "practical")
        self.assertEqual(network["exam_start_time"], "09:20")

    def test_kofia_upcoming_official_json(self):
        events = [kofia_event(spec, kofia_row(spec)[0]) for spec in KOFIA_SPECS]
        self.assertEqual({event["qualification_id"] for event in events},
                         {"P:2013-2422", "P:2013-2423", "P:2015-001261"})
        self.assertEqual(sorted(event["exam_start"] for event in events),
                         ["2026-11-29", "2026-11-29", "2026-12-20"])
        self.assertEqual(next(event for event in events
                              if event["qualification_id"] == "P:2013-2422")["registration_start"],
                         "2026-11-23")

    def test_aice_schedule_excludes_cancelled_professional(self):
        rows = aice_rows()
        self.assertEqual(len(rows), 6)
        self.assertEqual({row["grade"] for row in rows},
                         {"future", "junior", "basic", "associate"})
        self.assertEqual({row["exam_date"] for row in rows},
                         {"2026-11-28", "2026-12-18", "2026-12-19"})
        self.assertEqual(next(row for row in rows if row["grade"] == "future")["qualification_id"],
                         "P:2023-003043")


if __name__ == "__main__":
    unittest.main()
