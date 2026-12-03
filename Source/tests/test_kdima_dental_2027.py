"""Pin the issuer's 2027 timetable and preserve grade-specific exam days."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from build_catalog import INSERT_QUALIFICATION, base_row, create_schema as create_catalog_schema
from build_exam_events import INSERT_EVENT, create_schema as create_event_schema, empty_event
from import_kdima_dental_2027 import (
    QUALIFICATION_ID, SOURCE_ID, build_events, import_events, official_rows,
)
from import_kdima_dental_2026_winter import catalog_identity


class KdimaDental2027Tests(unittest.TestCase):
    def test_pinned_calendar_includes_all_four_exam_grades_and_phases(self) -> None:
        rows = official_rows()
        self.assertEqual(len(rows), 20)
        self.assertEqual(sum(row["grade"] == "3급" for row in rows), 6)
        self.assertEqual(sum(row["grade"] == "2급" and row["phase"] == "written"
                             for row in rows), 6)
        self.assertEqual(sum(row["grade"] == "2급" and row["phase"] == "practical"
                             for row in rows), 6)
        self.assertEqual(sum(row["grade"] == "1급" for row in rows), 2)
        self.assertIn({"grade": "2급", "phase": "practical", "phase_raw": "2급 실기",
                       "round": None, "exam_date": "2028-01-16", "region": "서울, 부산, 대전"}, rows)
        self.assertIn({"grade": "1급", "phase": "written", "phase_raw": "1급 서술",
                       "round": "제31회", "exam_date": "2027-12-19",
                       "region": "서울, 부산, 광주, 대전, 대구"}, rows)

    def test_import_is_repeatable_and_keeps_the_existing_winter_event(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with closing(sqlite3.connect(Path(directory) / "test.sqlite3")) as connection:
                connection.row_factory = sqlite3.Row
                create_catalog_schema(connection)
                create_event_schema(connection)
                for source_id in ("test-catalog", "kdima-dental-2026-winter"):
                    connection.execute(
                        "INSERT INTO source_dataset VALUES (?,?,?,?,?,?,?,?,?)",
                        (source_id, "test", "test", "https://kdima.or.kr/notice/1632",
                         "test", "2026-12-03", None, "test", 1),
                    )
                row = base_row(QUALIFICATION_ID, "private", "치과보험청구사",
                               {"id": "test-catalog"}, 1)
                row.update(grade="1급,2급,3급", managing_body="대한치과건강보험협회",
                           status="등록완료", registration_number="2015-006363")
                connection.execute(INSERT_QUALIFICATION, row)
                winter = empty_event("winter-original", "kdima-dental-2026-winter", 1,
                                     "치과보험청구사", {})
                winter.update(qualification_id=QUALIFICATION_ID, phase="practical",
                              exam_start="2027-01-17", exam_end="2027-01-17")
                connection.execute(INSERT_EVENT, winter)
                identity = catalog_identity(connection)
                events = build_events(official_rows(), identity)
                import_events(connection, events)
                import_events(connection, events)
                self.assertEqual(connection.execute(
                    "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,)
                ).fetchone()[0], 20)
                self.assertEqual(connection.execute(
                    "SELECT COUNT(*) FROM exam_event WHERE id='winter-original'"
                ).fetchone()[0], 1)
                self.assertEqual(connection.execute(
                    "SELECT COUNT(*) FROM exam_event WHERE source_id=? "
                    "AND (registration_start IS NOT NULL OR result_date IS NOT NULL)",
                    (SOURCE_ID,),
                ).fetchone()[0], 0)
                late = connection.execute(
                    "SELECT exam_start,schedule_year,exam_location FROM exam_event "
                    "WHERE id=?",
                    (f"{SOURCE_ID}:2028-01-16:2급:practical",),
                ).fetchone()
                self.assertEqual(tuple(late), ("2028-01-16", "2028", "서울, 부산, 대전"))


if __name__ == "__main__":
    unittest.main()
