"""Check the university notice's exact planned rounds and PQI mappings."""

from __future__ import annotations

import hashlib
import unittest

from import_knou_konula_2027 import (
    CALENDAR_PDF, EXPECTED_CALENDAR_PDF_SHA256, QUALIFICATIONS,
    ROUND_QUALIFICATIONS, build_events, official_rows,
)


class KnouKonula2027Tests(unittest.TestCase):
    def test_annual_calendar_pdf_is_preserved_as_evidence(self) -> None:
        original = CALENDAR_PDF.read_bytes()
        self.assertTrue(original.startswith(b"%PDF-"))
        self.assertEqual(hashlib.sha256(original).hexdigest(),
                         EXPECTED_CALENDAR_PDF_SHA256)

    def test_official_notice_has_three_planned_dates_for_five_qualifications(self) -> None:
        rows = official_rows()
        self.assertEqual(len(rows), 8)
        self.assertEqual(len({row["qualification_id"] for row in rows}), 5)
        self.assertEqual([sum(row["round"] == number for row in rows)
                          for number in (1, 2, 3)], [3, 2, 3])
        self.assertEqual({row["exam_date"] for row in rows},
                         {"2027-03-13", "2027-07-24", "2027-09-25"})
        self.assertTrue(all(row["registration_end"] < row["exam_date"] < row["result_date"]
                            and row["result_tentative"] for row in rows))

    def test_only_officially_named_grades_receive_an_event(self) -> None:
        rows = official_rows()
        identities = {qid: {"id": qid, "name": name, "registration_number": number}
                      for qid, (name, number) in QUALIFICATIONS.items()}
        events = build_events(rows, identities)
        self.assertEqual(len(events), sum(len(items) for items in ROUND_QUALIFICATIONS))
        self.assertEqual({event["qualification_id"] for event in events}, set(identities))
        self.assertTrue(all(event["schedule_year_basis"] == "official_tentative_announcement"
                            and "예정" in event["exam_title"] for event in events))
        self.assertEqual([event["exam_start"] for event in events if
                          event["qualification_id"] == "P:2012-0271"],
                         ["2027-03-13", "2027-09-25"])


if __name__ == "__main__":
    unittest.main()
