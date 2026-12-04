"""Validate pinned issuer CPT dates and repeatable import."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from build_catalog import INSERT_QUALIFICATION, base_row, create_schema as catalog_schema
from build_exam_events import create_schema as event_schema
from import_csk_cpt_december_2026 import (
    ISSUER, NAME, QID, SOURCE_ID, build_events, catalog_identity,
    import_events, official_rows,
)


class CskCptDecemberTests(unittest.TestCase):
    def test_issuer_page_has_two_open_cpt_sittings(self) -> None:
        self.assertEqual(official_rows(), [
            {"round": "2612", "session_code": "04",
             "registration_start": "2026-12-04", "registration_end": "2026-12-08",
             "exam_date": "2026-12-18", "exam_start_time": "13:50",
             "exam_end_time": "15:50"},
            {"round": "2612", "session_code": "05",
             "registration_start": "2026-12-04", "registration_end": "2026-12-10",
             "exam_date": "2026-12-22", "exam_start_time": "08:00",
             "exam_end_time": "08:40"},
        ])

    def test_import_requires_identity_and_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with closing(sqlite3.connect(Path(directory) / "test.sqlite3")) as connection:
                catalog_schema(connection)
                event_schema(connection)
                connection.execute(
                    "CREATE TABLE private_acquisition_evidence "
                    "(qualification_id TEXT,period_year INTEGER,annual_reported_count INTEGER)"
                )
                connection.execute(
                    "INSERT INTO source_dataset VALUES (?,?,?,?,?,?,?,?,?)",
                    ("test-catalog", "test", "test", "https://www.pqi.or.kr/",
                     "test", "2026-12-04", None, "test", 1),
                )
                qualification = base_row(QID, "private", NAME, {"id": "test-catalog"}, 1)
                qualification.update(managing_body=ISSUER, status="등록완료",
                                     registration_number="2014-2181")
                connection.execute(INSERT_QUALIFICATION, qualification)
                connection.execute(
                    "INSERT INTO private_acquisition_evidence VALUES (?,?,?)",
                    (QID, 2025, 2092),
                )
                catalog_identity(connection)
                events = build_events(official_rows())
                import_events(connection, events)
                import_events(connection, events)
                self.assertEqual(connection.execute(
                    "SELECT exam_start,exam_start_time,registration_start,"
                    "registration_end,result_date FROM exam_event WHERE source_id=? "
                    "ORDER BY exam_start", (SOURCE_ID,),
                ).fetchall(), [
                    ("2026-12-18", "13:50", "2026-12-04", "2026-12-08", None),
                    ("2026-12-22", "08:00", "2026-12-04", "2026-12-10", None),
                ])
                connection.execute(
                    "UPDATE private_acquisition_evidence SET annual_reported_count=999 "
                    "WHERE qualification_id=?", (QID,),
                )
                with self.assertRaisesRegex(ValueError, "cumulative >1,000"):
                    catalog_identity(connection)


if __name__ == "__main__":
    unittest.main()
