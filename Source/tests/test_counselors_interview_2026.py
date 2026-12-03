from __future__ import annotations

import sqlite3
import unittest
from contextlib import closing

import build_catalog
import build_exam_events
import import_counselors_interview_2026 as counseling


class CounselorsInterview2026Tests(unittest.TestCase):
    def test_official_panel_and_current_pqi_identity(self):
        row = counseling.official_row()
        self.assertEqual(row["exam_start"], "2026-11-28")
        self.assertEqual(row["registration_end"], "2026-10-23")
        self.assertEqual(row["result_date"], "2026-12-07")
        with closing(sqlite3.connect(counseling.ROOT / "catalog.sqlite3")) as connection:
            identity = counseling.catalog_identity(connection)
        self.assertEqual(identity["registration_number"], "2008-0420")

    def test_import_is_idempotent(self):
        with closing(sqlite3.connect(":memory:")) as connection:
            build_catalog.create_schema(connection)
            build_exam_events.create_schema(connection)
            connection.execute(
                "INSERT INTO source_dataset VALUES (?,?,?,?,?,?,?,?,?)",
                ("pqi", "PQI", "PQI", counseling.PQI_URL, "raw/test", "2026-11-25",
                 None, "test", 1),
            )
            connection.execute(
                "INSERT INTO qualification "
                "(id,family,name,grade,managing_body,status,registration_number,source_id,source_row) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (counseling.QUALIFICATION_ID, "private", "전문상담사", "1급,2급",
                 "사단법인 한국상담학회", "등록완료", "2008-0420", "pqi", 1),
            )
            identity = counseling.catalog_identity(connection)
            event = counseling.build_event(counseling.official_row(), identity)
            counseling.import_event(connection, event)
            counseling.import_event(connection, event)
            saved = connection.execute(
                "SELECT exam_start,phase,result_date FROM exam_event WHERE source_id=?",
                (counseling.SOURCE_ID,),
            ).fetchall()
            self.assertEqual([tuple(row) for row in saved],
                             [("2026-11-28", "practical_or_oral", "2026-12-07")])
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])


if __name__ == "__main__":
    unittest.main()
