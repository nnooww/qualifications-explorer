"""The second published CSAT school year must keep its own verified dates."""

from __future__ import annotations

import sqlite3
import unittest

from import_csat_2029_20261203 import DEFAULT_DATABASE, EVENT_ID, verify_official_document


class Csat2029AnnouncementTests(unittest.TestCase):
    def test_official_attachment_and_saved_event(self) -> None:
        self.assertEqual(len(verify_official_document()), 64)
        with sqlite3.connect(DEFAULT_DATABASE) as connection:
            connection.row_factory = sqlite3.Row
            qualification = connection.execute(
                "SELECT name,grade FROM qualification WHERE id='PUBLIC:csat'"
            ).fetchone()
            event = connection.execute(
                "SELECT exam_title,registration_start,registration_end,exam_start,result_date "
                "FROM exam_event WHERE id=?", (EVENT_ID,)
            ).fetchone()
        self.assertEqual(tuple(qualification), ("대학수학능력시험", "대입"))
        self.assertEqual(event["exam_title"], "2029학년도 대학수학능력시험")
        self.assertEqual((event["registration_start"], event["registration_end"]),
                         (None, None))
        self.assertEqual((event["exam_start"], event["result_date"]),
                         ("2028-11-16", "2028-12-08"))


if __name__ == "__main__":
    unittest.main()
