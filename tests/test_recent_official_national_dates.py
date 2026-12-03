"""Check official notices that supplied previously missing next exam dates."""

import sqlite3
import unittest
from contextlib import closing

import import_korcham_2027_notice as korcham
import import_kuksiwon_cbt_2026_fall as cbt
import import_kuksiwon_pbt_2026_fall as kuksiwon


class RecentOfficialNationalDatesTests(unittest.TestCase):
    def test_korcham_fixed_dates_exclude_generic_first_center_day(self):
        rows, _ = korcham.official_dates()
        self.assertEqual(len(rows), 10)
        self.assertEqual(
            sorted({row["exam_date"] for row in rows if row["qualification_id"] == korcham.VISUAL_ID}),
            ["2027-01-23", "2027-02-20", "2027-04-03", "2027-05-08",
             "2027-07-03", "2027-08-07", "2027-10-02", "2027-11-06"],
        )
        self.assertNotIn("2027-01-08", {row["exam_date"] for row in rows})

    def test_kuksiwon_current_exam_dates_are_saved_once(self):
        expected = {row["name"]: row["exam_date"] for row in kuksiwon.official_rows()}
        self.assertEqual(len(expected), 10)
        with closing(sqlite3.connect(kuksiwon.ROOT / "catalog.sqlite3")) as connection:
            actual = connection.execute(
                "SELECT qualification_name, exam_start FROM exam_event WHERE source_id=?",
                (kuksiwon.SOURCE_ID,),
            ).fetchall()
        self.assertEqual(dict(actual), expected)
        self.assertEqual(len(actual), 10)
        self.assertEqual(expected["물리치료사"], "2026-12-13")

    def test_kuksiwon_cbt_dates_and_emergency_grades_are_distinct(self):
        expected = {row["name"]: row["exam_date"] for row in cbt.official_rows()}
        self.assertEqual(expected, {
            "응급구조사": "2026-11-28",
            "언어재활사": "2026-12-05",
            "안경사": "2026-12-19",
        })
        with closing(sqlite3.connect(cbt.ROOT / "catalog.sqlite3")) as connection:
            actual = connection.execute(
                "SELECT qualification_name, exam_start FROM exam_event WHERE source_id=?",
                (cbt.SOURCE_ID,),
            ).fetchall()
            emergency = connection.execute(
                "SELECT exam_title FROM exam_event WHERE qualification_id='NP:응급구조사' "
                "AND exam_start='2026-11-28' ORDER BY exam_title"
            ).fetchall()
        self.assertEqual(dict(actual), expected)
        self.assertEqual(len(actual), 3)
        self.assertEqual(len(emergency), 2)
        self.assertEqual({title[0].split(" 응급구조사")[0][-2:] for title in emergency},
                         {"1급", "2급"})


if __name__ == "__main__":
    unittest.main()
