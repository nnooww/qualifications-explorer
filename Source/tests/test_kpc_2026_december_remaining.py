"""Validate six KPC December sessions and the >1,000 threshold guard."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from build_catalog import INSERT_QUALIFICATION, base_row, create_schema as catalog_schema
from build_exam_events import create_schema as event_schema
from import_kpc_2026_december_remaining import (
    IDENTITIES, SOURCE_ID, build_events, catalog_identities, import_events, official_rows,
)


class KpcDecemberTests(unittest.TestCase):
    def test_six_named_awards_have_exact_december_dates(self) -> None:
        rows = official_rows()
        self.assertEqual({row["qualification_id"] for row in rows}, set(IDENTITIES))
        self.assertEqual(sum(row["exam_date"] == "2026-12-19" for row in rows), 2)
        self.assertEqual(sum(row["exam_date"] == "2026-12-12" for row in rows), 4)
        self.assertEqual({row["result_date"] for row in rows},
                         {"2026-12-31", "2027-01-08"})

    def test_idempotent_import_and_threshold_guard(self) -> None:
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
                     "test", "2026-12-03", None, "test", 1),
                )
                for qid, (name, registration, accreditation) in IDENTITIES.items():
                    row = base_row(qid, "private", name, {"id": "test-catalog"}, 1)
                    row.update(managing_body="한국생산성본부", status="등록완료",
                               registration_number=registration,
                               accredited=accreditation)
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
                    "SELECT COUNT(*) FROM exam_event WHERE source_id=?",
                    (SOURCE_ID,),
                ).fetchone()[0], 6)
                connection.execute(
                    "UPDATE private_acquisition_evidence SET annual_reported_count=999 "
                    "WHERE qualification_id='P:2008-0191'"
                )
                with self.assertRaises(ValueError):
                    catalog_identities(connection)


if __name__ == "__main__":
    unittest.main()
