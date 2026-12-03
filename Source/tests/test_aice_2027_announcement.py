"""Validate the AICE image transcription and repeatable 2027 import."""

from __future__ import annotations

import sqlite3
import sys
import tempfile
import unittest
from collections import Counter
from contextlib import closing
from pathlib import Path

from build_catalog import INSERT_QUALIFICATION, base_row, create_schema as catalog_schema
from build_exam_events import create_schema as event_schema
from import_aice_2027_announcement import (
    FUTURE_QID, GENERAL_QID, SOURCE_ID, build_events, catalog_identities,
    import_events, official_rows,
)
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
import search_index
import server


class Aice2027AnnouncementTests(unittest.TestCase):
    def test_pinned_notice_has_28_explicit_exam_days(self) -> None:
        rows = official_rows()
        self.assertEqual(Counter(r["grade"] for r in rows), {
            "future": 4, "junior": 4, "basic": 8,
            "associate": 8, "professional": 4,
        })
        self.assertEqual({r["exam_date"] for r in rows if r["grade"] == "future"},
                         {"2027-01-30", "2027-04-24", "2027-07-31", "2027-10-30"})
        self.assertEqual({r["exam_date"] for r in rows if r["grade"] == "professional"},
                         {"2027-03-26", "2027-03-27", "2027-09-24", "2027-09-25"})
        self.assertEqual(sum(r["offline_exam_day"] for r in rows), 4)
        self.assertEqual({r["registration_start"] for r in rows
                          if r["exam_date"] == "2027-01-30"}, {"2026-12-28"})

    def test_import_is_idempotent_and_does_not_invent_result_dates(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with closing(sqlite3.connect(Path(directory) / "test.sqlite3")) as connection:
                catalog_schema(connection)
                event_schema(connection)
                connection.execute(
                    "CREATE TABLE qnet_catalog_map "
                    "(qnet_code TEXT, qualification_id TEXT)"
                )
                connection.execute(
                    "CREATE TABLE private_acquisition_evidence "
                    "(qualification_id TEXT,period_year INTEGER,annual_reported_count INTEGER)"
                )
                connection.execute(
                    "INSERT INTO source_dataset VALUES (?,?,?,?,?,?,?,?,?)",
                    ("test-catalog", "test", "test", "https://www.pqi.or.kr/",
                     "test", "2026-12-03", None, "test", 1),
                )
                for qid, name, grade, registration in (
                    (FUTURE_QID, "AICE Future", "1급,2급,3급", "2023-003043"),
                    (GENERAL_QID, "AI CERTIFICATE FOR EVERYONE",
                     "Professional,Associate,Basic,Junior", "2022-004642"),
                ):
                    row = base_row(qid, "private", name, {"id": "test-catalog"}, 1)
                    row.update(grade=grade, managing_body="주식회사 케이티",
                               status="등록완료", registration_number=registration)
                    connection.execute(INSERT_QUALIFICATION, row)
                    connection.execute(
                        "INSERT INTO private_acquisition_evidence VALUES (?,?,?)",
                        (qid, 2025, 1001),
                    )
                catalog_identities(connection)
                events = build_events(official_rows())
                import_events(connection, events)
                import_events(connection, events)
                self.assertEqual(connection.execute(
                    "SELECT COUNT(*), SUM(result_date IS NULL) FROM exam_event "
                    "WHERE source_id=?", (SOURCE_ID,),
                ).fetchone(), (28, 28))
                self.assertEqual(connection.execute(
                    "SELECT COUNT(*) FROM exam_event WHERE source_id=? "
                    "AND in_person_registration_start IS NOT NULL", (SOURCE_ID,),
                ).fetchone()[0], 4)
                connection.row_factory = sqlite3.Row
                for query in ("AICE Basic", "AICE Associate", "AICE Professional",
                              "AICE Junior", "Basic", "Associate"):
                    self.assertEqual(search_index.search_ids(connection, query)[0],
                                     GENERAL_QID, query)
                self.assertIn(GENERAL_QID, search_index.search_ids(connection, "AICE"))
                self.assertEqual(search_index.search_ids(connection, "AICE Future")[0],
                                 FUTURE_QID)
                for query, expected in (
                    ("AICE Junior", "2027-01-30"),
                    ("AICE Basic", "2027-02-26"),
                    ("AICE Associate", "2027-03-26"),
                    ("AICE Professional", "2027-03-26"),
                ):
                    grade = server.aice_requested_grade(GENERAL_QID, query)
                    event = server.next_saved_event(
                        connection, GENERAL_QID, requested_aice_grade=grade,
                    )
                    self.assertIsNotNone(event, query)
                    self.assertEqual(event["exam_start"], expected, query)
                    self.assertIn(query, event["exam_title"])


if __name__ == "__main__":
    unittest.main()
