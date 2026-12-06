"""Ensure the announced result date only updates the exact personal sitting."""

import sqlite3
import unittest
from contextlib import closing

from update_kkf_round120_groomer_result_2026_private_high_agent import (
    APPLICATION_URL, EVENT_ID, EXAM_DATE, NOTICE_URL, QID, RESULT_DATE,
    apply_result, verify_official_sources,
)


def memory_catalog() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.executescript("""
        CREATE TABLE qualification (
            id TEXT PRIMARY KEY, name TEXT, managing_body TEXT,
            status TEXT, grade TEXT, registration_number TEXT
        );
        CREATE TABLE exam_event (
            id TEXT PRIMARY KEY, qualification_id TEXT, source_id TEXT,
            exam_title TEXT, round_label TEXT, exam_start TEXT, exam_end TEXT,
            registration_start TEXT, registration_end TEXT, result_date TEXT,
            source_record_url TEXT
        );
    """)
    connection.execute(
        "INSERT INTO qualification VALUES (?,?,?,?,?,?)",
        (QID, "애견미용사", "사단법인한국애견연맹", "등록완료",
         "사범,교사,1급,2급,3급", "2008-0204"),
    )
    connection.execute(
        "INSERT INTO exam_event VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (EVENT_ID, QID, "kkf-groomer-applications-20261125",
         "제120회 KKF 전국 애견미용사 자격검정(개인)", "제120회",
         EXAM_DATE, EXAM_DATE, "2026-11-02", "2026-11-27", None,
         APPLICATION_URL),
    )
    connection.execute(
        "INSERT INTO exam_event VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        ("other:institution-20261207", QID, "kkf-groomer-additions-20261203",
         "제2227회 KKF 자격검정 (애견미용사)", None,
         "2026-12-07", "2026-12-07", "2026-11-07", "2026-11-30",
         None, APPLICATION_URL),
    )
    connection.commit()
    return connection


class KkfRound120GroomerResultTests(unittest.TestCase):
    def test_official_notice_and_pqi_grade_evidence(self) -> None:
        evidence = verify_official_sources()
        self.assertEqual(evidence["2025_grade3_acquirers"], 3879)
        self.assertEqual(evidence["exam_date"], EXAM_DATE)
        self.assertEqual(evidence["result_date"], RESULT_DATE)
        self.assertIn("16:00", evidence["result_time"])

    def test_only_personal_sitting_changes_and_repeat_is_safe(self) -> None:
        with closing(memory_catalog()) as connection:
            first = apply_result(connection)
            second = apply_result(connection)
            self.assertEqual(first["rows_changed"], 1)
            self.assertEqual(second["rows_changed"], 0)
            personal = connection.execute(
                "SELECT result_date,source_record_url FROM exam_event WHERE id=?", (EVENT_ID,),
            ).fetchone()
            institution = connection.execute(
                "SELECT result_date FROM exam_event WHERE id='other:institution-20261207'",
            ).fetchone()
            self.assertEqual(personal, (RESULT_DATE, NOTICE_URL))
            self.assertEqual(institution, (None,))

    def test_mismatched_round_rejected_without_update(self) -> None:
        with closing(memory_catalog()) as connection:
            connection.execute(
                "UPDATE exam_event SET round_label='제119회' WHERE id=?", (EVENT_ID,),
            )
            with self.assertRaisesRegex(ValueError, "identity changed"):
                apply_result(connection)
            self.assertIsNone(connection.execute(
                "SELECT result_date FROM exam_event WHERE id=?", (EVENT_ID,),
            ).fetchone()[0])


if __name__ == "__main__":
    unittest.main()
