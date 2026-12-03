from __future__ import annotations

import sqlite3
import unittest
from contextlib import closing

import build_catalog
import build_exam_events
import import_khta_horticultural_2027 as khta


class KhtaHorticultural2027Tests(unittest.TestCase):
    def test_official_notice_and_current_pqi_identity(self):
        row = khta.official_row()
        self.assertEqual(row["registration_start"], "2026-11-24")
        self.assertEqual(row["registration_end"], "2026-11-30")
        self.assertEqual(row["exam_start"], "2027-01-09")
        self.assertEqual(row["result_date"], "2027-01-15")
        with closing(sqlite3.connect(khta.ROOT / "catalog.sqlite3")) as connection:
            identity = khta.catalog_identity(connection)
        self.assertEqual(identity["registration_number"], "2008-0243")

    def test_import_is_idempotent(self):
        with closing(sqlite3.connect(":memory:")) as connection:
            build_catalog.create_schema(connection)
            build_exam_events.create_schema(connection)
            connection.execute(
                "INSERT INTO source_dataset VALUES (?,?,?,?,?,?,?,?,?)",
                ("pqi", "PQI", "PQI", "https://www.pqi.or.kr/", "raw/test",
                 "2026-11-25", None, "test", 1),
            )
            connection.execute(
                "INSERT INTO qualification "
                "(id,family,name,grade,managing_body,status,registration_number,source_id,source_row) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (khta.QUALIFICATION_ID, "private", "복지원예사", "슈퍼바이저,1급,2급,3급",
                 "(사)한국원예치료복지협회", "등록완료", "2008-0243", "pqi", 1),
            )
            identity = khta.catalog_identity(connection)
            event = khta.build_event(khta.official_row(), identity)
            khta.import_event(connection, event)
            khta.import_event(connection, event)
            saved = connection.execute(
                "SELECT exam_start,registration_start,registration_end,result_date "
                "FROM exam_event WHERE source_id=?", (khta.SOURCE_ID,),
            ).fetchall()
            self.assertEqual([tuple(row) for row in saved],
                             [("2027-01-09", "2026-11-24", "2026-11-30", "2027-01-15")])
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])


if __name__ == "__main__":
    unittest.main()
