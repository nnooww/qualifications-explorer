"""Validate exact AIDE JSON dates, issuer link and repeatable import."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from collections import Counter
from contextlib import closing
from pathlib import Path

from build_catalog import INSERT_QUALIFICATION, base_row, create_schema as catalog_schema
from build_exam_events import create_schema as event_schema
from import_aide_2026_2027 import (
    EXPECTED_DAYS, NAME, QID, SOURCE_ID, build_events, catalog_identity,
    cumulative_acquisitions, import_events, issuer_link, official_rows,
)


class AideScheduleTests(unittest.TestCase):
    def test_source_chain_and_12_exact_grade_dates(self) -> None:
        issuer_link()
        self.assertEqual(cumulative_acquisitions(), 21524)
        rows = official_rows()
        self.assertEqual(Counter(row["grade"] for row in rows), {1: 6, 2: 6})
        self.assertEqual({row["exam_date"] for row in rows}, set(EXPECTED_DAYS))
        self.assertTrue(all(row["result_date"] > row["exam_date"] for row in rows))
        self.assertTrue(all(row["exam_time"] == ("14:00" if row["grade"] == 1 else "10:00")
                            for row in rows))

    def test_repeat_import_keeps_12_distinct_records(self) -> None:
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
                row.update(grade="1급,2급", managing_body="사단법인 한국인공지능협회",
                           status="등록완료", registration_number="2021-000946")
                connection.execute(INSERT_QUALIFICATION, row)
                catalog_identity(connection)
                events = build_events(official_rows())
                import_events(connection, events)
                import_events(connection, events)
                self.assertEqual(connection.execute(
                    "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,),
                ).fetchone()[0], 12)
                self.assertEqual(connection.execute(
                    "SELECT COUNT(DISTINCT source_record_id) FROM exam_event "
                    "WHERE source_id=? AND result_date IS NOT NULL", (SOURCE_ID,),
                ).fetchone()[0], 12)


if __name__ == "__main__":
    unittest.main()
