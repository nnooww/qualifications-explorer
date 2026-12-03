"""Check Q-Net's early 2027 professional announcements and catalog mappings."""

import sqlite3
import unittest

import import_qnet_water_2027 as water
import import_qnet_welfare_2027 as welfare


def catalog() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.execute(
        "CREATE TABLE qualification (id TEXT, name TEXT, family TEXT, status TEXT)"
    )
    connection.executemany(
        "INSERT INTO qualification VALUES (?, ?, 'national_professional', NULL)",
        [*welfare.QUALIFICATIONS,
         *((identifier, name) for identifier, name, _ in water.GENERAL_QUALIFICATIONS),
         water.SPECIAL_QUALIFICATION],
    )
    return connection


class OfficialEarly2027ScheduleTest(unittest.TestCase):
    def test_social_worker_first_grade_not_general_or_second_grade_exam(self):
        record = welfare.official_record()
        connection = catalog()
        try:
            events = welfare.build_events(record, connection)
        finally:
            connection.close()
        self.assertEqual({event["qualification_id"] for event in events},
                         {"NP:사회복지사", "QN:S:9738"})
        self.assertEqual({event["exam_start"] for event in events}, {"2027-01-16"})
        self.assertEqual({event["registration_start"] for event in events}, {"2026-12-07"})
        self.assertTrue(all("1급" in event["exam_title"] for event in events))

    def test_water_three_rounds_and_restricted_third_grade(self):
        general, special = water.official_rows()
        self.assertEqual([row["exam_date"] for row in general],
                         ["2027-02-20", "2027-06-12", "2027-10-02"])
        self.assertEqual(special["exam_date"], "2027-06-12")
        self.assertIn("제37회부터 제40회까지", special["eligibility"])
        connection = catalog()
        try:
            events = water.build_events(general, special, connection)
        finally:
            connection.close()
        self.assertEqual(len(events), 18)
        self.assertEqual({event["qualification_id"] for event in events},
                         {"NP:정수시설운영관리사", "QN:S:9739", "QN:S:9740"})
        self.assertEqual({event["exam_start"] for event in events},
                         {"2027-02-20", "2027-06-12", "2027-10-02"})
        self.assertEqual({event["phase"] for event in events},
                         {"written", "practical"})
        self.assertEqual({event["result_date"] for event in events if event["round_label"] == "제41회"},
                         {"2027-03-24", "2027-04-28"})


if __name__ == "__main__":
    unittest.main()
