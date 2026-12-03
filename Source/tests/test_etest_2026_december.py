"""Guard e-Test's issuer-linked December timetable transcription."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from build_catalog import INSERT_QUALIFICATION, base_row, create_schema as create_catalog_schema
from build_exam_events import create_schema as create_event_schema
from import_etest_2026_december import (
    ISSUER, QUALIFICATION_ID, QUALIFICATION_NAME, SOURCE_ID,
    build_events, catalog_identity, import_events, official_rows,
)


class EtestDecemberTests(unittest.TestCase):
    def test_both_official_december_dates_have_complete_fields(self) -> None:
        rows = official_rows()
        self.assertEqual([(r["exam_date"], r["registration_end"], r["result_date"])
                          for r in rows], [
                              ("2026-12-05", "2026-11-28", "2026-12-19"),
                              ("2026-12-19", "2026-12-12", "2027-01-02"),
                          ])
        self.assertTrue(all(r["registration_start"] == "2026-10-01" for r in rows))

    def test_import_is_repeatable_and_links_exact_issuer(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with closing(sqlite3.connect(Path(directory) / "test.sqlite3")) as connection:
                create_catalog_schema(connection)
                create_event_schema(connection)
                connection.execute(
                    "INSERT INTO source_dataset VALUES (?,?,?,?,?,?,?,?,?)",
                    ("test-catalog", "test", "test", "http://www.e-test.co.kr/",
                     "test", "2026-12-03", None, "test", 1),
                )
                row = base_row(QUALIFICATION_ID, "private", QUALIFICATION_NAME,
                               {"id": "test-catalog"}, 1)
                row.update(managing_body=ISSUER, status="등록완료",
                           registration_number="2008-0650")
                connection.execute(INSERT_QUALIFICATION, row)
                catalog_identity(connection)
                events = build_events(official_rows())
                import_events(connection, events)
                import_events(connection, events)
                self.assertEqual(connection.execute(
                    "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,)
                ).fetchone()[0], 2)
                self.assertEqual(connection.execute(
                    "SELECT COUNT(*) FROM exam_event WHERE source_id=? "
                    "AND registration_start IS NOT NULL AND registration_end IS NOT NULL "
                    "AND exam_start IS NOT NULL AND result_date IS NOT NULL",
                    (SOURCE_ID,),
                ).fetchone()[0], 2)


if __name__ == "__main__":
    unittest.main()
