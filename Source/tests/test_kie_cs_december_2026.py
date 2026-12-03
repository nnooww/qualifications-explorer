"""Check KIE CS Leaders December 2026 date and repeat import."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from build_catalog import INSERT_QUALIFICATION, base_row, create_schema as catalog_schema
from build_exam_events import create_schema as event_schema
from import_kie_cs_december_2026 import (
    NAME, QID, SOURCE_ID, build_event, catalog_identity, import_event, official_row,
)


class CsLeadersDecemberTests(unittest.TestCase):
    def test_official_date(self) -> None:
        self.assertEqual(official_row(), {
            "round": "제26-12회", "registration_start": "2026-11-23",
            "registration_end": "2026-12-06", "exam_date": "2026-12-13",
            "result_date": "2026-12-18",
        })

    def test_repeat_import_keeps_one_december_row(self) -> None:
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
                           registration_number="2008-0045", accredited="공인")
                connection.execute(INSERT_QUALIFICATION, row)
                catalog_identity(connection)
                event = build_event(official_row())
                import_event(connection, event)
                import_event(connection, event)
                self.assertEqual(connection.execute(
                    "SELECT exam_start,result_date FROM exam_event WHERE source_id=?",
                    (SOURCE_ID,),
                ).fetchall(), [("2026-12-13", "2026-12-18")])


if __name__ == "__main__":
    unittest.main()
