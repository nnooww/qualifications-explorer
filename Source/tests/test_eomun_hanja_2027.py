"""Protect the imported 2027 Korean Language Society regular calendar."""

from __future__ import annotations

import sqlite3
import unittest

import import_eomun_hanja_2027 as schedule


class EomunHanja2027Tests(unittest.TestCase):
    def test_official_calendar_and_stored_events(self) -> None:
        rows = schedule.reviewed_rows()
        self.assertEqual([row["round"] for row in rows], [116, 117, 118, 119])
        with sqlite3.connect(schedule.ROOT / "catalog.sqlite3") as connection:
            identity = schedule.catalog_identity(connection)
            self.assertEqual(identity["registration_number"], "2008-0645")
            stored = connection.execute(
                "SELECT source_row, source_record_url, registration_start, "
                "registration_end, exam_start, result_date FROM exam_event "
                "WHERE source_id=? ORDER BY source_row", (schedule.SOURCE_ID,),
            ).fetchall()
            source = connection.execute(
                "SELECT sha256, raw_path, source_url FROM source_dataset WHERE id=?",
                (schedule.SOURCE_ID,),
            ).fetchone()
        self.assertEqual(len(stored), 4)
        self.assertEqual([record[2:] for record in stored], [
            (row["registration_start"], row["registration_end"],
             row["exam_date"], row["result_date"])
            for row in rows
        ])
        self.assertTrue(all(record[1] == schedule.IMAGE_URL for record in stored))
        self.assertEqual(tuple(source), (
            schedule.IMAGE_SHA256,
            "raw/eomun_hanja_2027_popup_20261206.jpg",
            schedule.IMAGE_URL,
        ))


if __name__ == "__main__":
    unittest.main()
