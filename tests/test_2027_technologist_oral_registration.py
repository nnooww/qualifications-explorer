"""The reviewed 2027 기술사 notice has two separate interview application windows."""

from __future__ import annotations

import sqlite3
import unittest

import fitz

from build_2027_other_grades import (
    DB,
    PDF,
    build_high_events,
    catalog_index,
    high_schedule_dates,
    high_subjects,
    source_document,
)


EXPECTED = {
    141: (("2027-03-08", "2027-03-11"), ("2027-03-29", "2027-04-01")),
    142: (("2027-06-21", "2027-06-24"), ("2027-07-05", "2027-07-08")),
    143: (("2027-09-20", "2027-09-23"), ("2027-11-01", "2027-11-04")),
}


class TechnologistOralRegistrationTests(unittest.TestCase):
    def test_pdf_confirms_all_round_windows_and_other_grade_is_unchanged(self) -> None:
        source_document()  # checks the reviewed official PDF SHA-256
        with fitz.open(PDF) as document:
            dates = high_schedule_dates(document)
        for number, windows in EXPECTED.items():
            with self.subTest(round=number):
                period = dates["기술사"][number]["practical_or_oral"]
                self.assertEqual(period["registration_periods"], windows)
                self.assertEqual(period["registration"], windows[0])
                self.assertEqual(period["registration_raw"].count(" ~ "), 2)
        self.assertEqual(dates["기능장"][81]["practical"]["registration"],
                         ("2027-02-02", "2027-02-05"))
        self.assertIsNone(dates["기능장"][81]["practical"]["registration_raw"])

    def test_information_management_events_keep_exam_identity_and_both_windows(self) -> None:
        source = source_document()
        with fitz.open(PDF) as document:
            dates = high_schedule_dates(document)
            subjects = [row for row in high_subjects(document)
                        if row["grade"] == "기술사" and row["name"] == "정보관리"]
        self.assertEqual(len(subjects), 1)
        with sqlite3.connect(DB) as connection:
            catalog = catalog_index(connection)
        events, audit = build_high_events(subjects, dates, catalog, source)
        self.assertEqual(len(events), 6)
        self.assertEqual(audit[0]["status"], "matched")
        oral = {int(event["round_label"].split()[-1].removesuffix("회")): event
                for event in events if event["phase"] == "practical_or_oral"}
        self.assertEqual(set(oral), set(EXPECTED))
        for number, windows in EXPECTED.items():
            with self.subTest(round=number):
                event = oral[number]
                self.assertEqual((event["registration_start"], event["registration_end"]),
                                 windows[0])
                self.assertIn(windows[0][0].replace("-", "."), event["online_registration_raw"])
                self.assertIn(windows[1][0].replace("-", "."), event["online_registration_raw"])
                self.assertEqual(event["source_record_url"], source["download_url"])


if __name__ == "__main__":
    unittest.main()
