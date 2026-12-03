"""Check both official PC Master stages and safe repeat imports."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from build_catalog import INSERT_QUALIFICATION, base_row, create_schema as catalog_schema
from build_exam_events import create_schema as event_schema
from import_kie_pc_master_2026_december import (
    NAME, QID, SOURCE_ID, build_events, catalog_identity, import_events, official_rows,
)


class PcMasterScheduleTests(unittest.TestCase):
    def test_two_distinct_stages_have_official_dates(self) -> None:
        rows = official_rows()
        self.assertEqual({row["stage"] for row in rows}, {"1차", "2차"})
        self.assertEqual({row["exam_date"] for row in rows}, {"2026-12-13"})
        self.assertEqual({row["result_date"] for row in rows}, {"2026-12-18"})

    def test_repeat_import_keeps_two_events(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with closing(sqlite3.connect(Path(directory) / "test.sqlite3")) as connection:
                catalog_schema(connection)
                event_schema(connection)
                connection.execute(
                    "INSERT INTO source_dataset VALUES (?,?,?,?,?,?,?,?,?)",
                    ("test-catalog", "test", "test", "https://www.pqi.or.kr/",
                     "test", "2026-12-03", None, "test", 1),
                )
                row = base_row(QID, "private", NAME, {"id": "test-catalog"}, 1)
                row.update(managing_body="(사)한국정보평가협회", status="등록완료",
                           registration_number="2008-0043", accredited="공인")
                connection.execute(INSERT_QUALIFICATION, row)
                catalog_identity(connection)
                events = build_events(official_rows())
                import_events(connection, events)
                import_events(connection, events)
                actual = connection.execute(
                    "SELECT phase_raw,registration_start,registration_end,exam_start,result_date "
                    "FROM exam_event WHERE source_id=? ORDER BY phase_raw", (SOURCE_ID,),
                ).fetchall()
                self.assertEqual(actual, [
                    ("1차", "2026-11-23", "2026-12-06", "2026-12-13", "2026-12-18"),
                    ("2차", "2026-11-23", "2026-12-06", "2026-12-13", "2026-12-18"),
                ])


if __name__ == "__main__":
    unittest.main()
