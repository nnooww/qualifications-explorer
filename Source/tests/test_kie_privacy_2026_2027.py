"""Validate KIE dates while holding import without distinct-holder proof."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from build_catalog import INSERT_QUALIFICATION, base_row, create_schema as catalog_schema
from build_exam_events import create_schema as event_schema
from import_kie_privacy_2026_2027 import (
    NAME, QID, SOURCE_ID, acquisition_evidence, build_events, catalog_identity,
    import_events, official_rows,
)


class KiePrivacyTests(unittest.TestCase):
    def test_pqi_count_does_not_prove_distinct_threshold_and_two_official_rounds(self) -> None:
        self.assertEqual(acquisition_evidence(), {
            "reported_sum_of_annual_rows": 1277,
            "largest_single_year": {"year": 2015, "acquirers": 184},
            "cumulative_distinct_over_1000_verified": False,
        })
        self.assertEqual(official_rows(), [
            {"round": "제26-12회", "registration_start": "2026-11-23",
             "registration_end": "2026-12-06", "exam_date": "2026-12-13",
             "result_date": "2026-12-18"},
            {"round": "제27-1회", "registration_start": "2026-12-21",
             "registration_end": "2026-12-29", "exam_date": "2027-01-10",
             "result_date": "2027-01-15"},
        ])

    def test_import_is_held_without_distinct_holder_proof(self) -> None:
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
                           registration_number="2011-0713")
                connection.execute(INSERT_QUALIFICATION, row)
                catalog_identity(connection)
                events = build_events(official_rows())
                with self.assertRaisesRegex(ValueError, "import held"):
                    import_events(connection, events)
                actual = connection.execute(
                    "SELECT exam_start,result_date,phase FROM exam_event WHERE source_id=? "
                    "ORDER BY exam_start", (SOURCE_ID,),
                ).fetchall()
                self.assertEqual(actual, [])


if __name__ == "__main__":
    unittest.main()
