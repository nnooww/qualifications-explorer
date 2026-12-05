"""Guard the one-event result update against wrong rounds and collateral edits."""

from __future__ import annotations

import sqlite3
import unittest

import import_seaman_aquatic_2027_result as result_import


class AquaticDiseaseResultTests(unittest.TestCase):
    def connection(self) -> sqlite3.Connection:
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        connection.execute(
            "CREATE TABLE exam_event ("
            "id TEXT PRIMARY KEY, source_id TEXT, source_row INTEGER, "
            "source_record_url TEXT, qualification_id TEXT, qualification_name TEXT, "
            "exam_title TEXT, round_label TEXT, phase TEXT, schedule_year TEXT, "
            "registration_start TEXT, registration_end TEXT, exam_start TEXT, "
            "exam_end TEXT, result_date TEXT, result_date_end TEXT, note TEXT)"
        )
        values = (
            result_import.EVENT_ID, "seaman-2027-aquatic-disease-notice", 1,
            result_import.NOTICE_URL, "NP:수산질병관리사", "수산질병관리사",
            "제24회 수산질병관리사 국가시험", "제24회", "written", "2027",
            "2027-01-11", "2027-01-13", "2027-01-30", "2027-01-30",
            None, None, "keep unchanged",
        )
        connection.execute(
            "INSERT INTO exam_event VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", values
        )
        connection.execute(
            "INSERT INTO exam_event VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            ("different-event", *values[1:]),
        )
        connection.commit()
        return connection

    def test_issuer_pdf_pins_round_exam_and_result_publication_time(self):
        self.assertEqual(result_import.verify_pdf(), "2027. 2. 4.(목), 15:00")

    def test_only_saved_round24_result_changes_and_reimport_is_noop(self):
        with self.connection() as connection:
            before = result_import.get_event(connection)
            other_before = dict(connection.execute(
                "SELECT * FROM exam_event WHERE id='different-event'"
            ).fetchone())
            self.assertTrue(result_import.import_result(connection))
            after = result_import.get_event(connection)
            self.assertEqual({k for k in before if before[k] != after[k]}, {"result_date"})
            self.assertEqual(after["result_date"], "2027-02-04")
            self.assertEqual(dict(connection.execute(
                "SELECT * FROM exam_event WHERE id='different-event'"
            ).fetchone()), other_before)
            self.assertFalse(result_import.import_result(connection))
            self.assertEqual(result_import.get_event(connection), after)

    def test_wrong_round_blocks_update(self):
        with self.connection() as connection:
            connection.execute(
                "UPDATE exam_event SET round_label='제23회' WHERE id=?",
                (result_import.EVENT_ID,),
            )
            with self.assertRaisesRegex(ValueError, "round_label"):
                result_import.import_result(connection)
            self.assertIsNone(result_import.get_event(connection)["result_date"])


if __name__ == "__main__":
    unittest.main()
