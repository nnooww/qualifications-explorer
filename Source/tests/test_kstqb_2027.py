"""Validate KSTQB's named 2027 exams and exact PQI identity links."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from collections import Counter
from contextlib import closing
from pathlib import Path

from build_catalog import INSERT_QUALIFICATION, base_row, create_schema as create_catalog_schema
from build_exam_events import create_schema as create_event_schema
from import_kstqb_2027 import (
    IDENTITIES, PROVIDER, SOURCE_ID, build_events, catalog_identities,
    import_events, official_rows,
)


class KstqbCalendarTests(unittest.TestCase):
    def test_official_calendar_maps_only_three_registered_awards(self) -> None:
        rows = official_rows()
        self.assertEqual(Counter(row["kind"] for row in rows),
                         Counter({"basic": 3, "iso29119": 5, "genait": 7}))
        self.assertEqual({row["qualification_id"] for row in rows},
                         {identity[0] for identity in IDENTITIES.values()})
        self.assertTrue(any(row["kind"] == "genait" and row["special"]
                            and row["exam_date"] == "2027-02-16" for row in rows))
        self.assertTrue(any(row["kind"] == "iso29119"
                            and row["exam_date"] == "2027-12-15" for row in rows))
        self.assertTrue(all(row["registration_start"] < row["registration_end"]
                            < row["exam_date"] for row in rows))

    def test_import_is_repeatable_and_leaves_unpublished_results_empty(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with closing(sqlite3.connect(Path(directory) / "test.sqlite3")) as connection:
                create_catalog_schema(connection)
                create_event_schema(connection)
                connection.execute(
                    "INSERT INTO source_dataset VALUES (?,?,?,?,?,?,?,?,?)",
                    ("test-catalog", "test", "test", "https://kstqb.org/",
                     "test", "2026-12-03", None, "test", 3),
                )
                for qid, name, registration in IDENTITIES.values():
                    row = base_row(qid, "private", name, {"id": "test-catalog"}, 1)
                    row.update(managing_body=PROVIDER, status="등록완료",
                               registration_number=registration)
                    connection.execute(INSERT_QUALIFICATION, row)
                catalog_identities(connection)
                events = build_events(official_rows())
                import_events(connection, events)
                import_events(connection, events)
                self.assertEqual(connection.execute(
                    "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,)
                ).fetchone()[0], 15)
                self.assertEqual(connection.execute(
                    "SELECT COUNT(*) FROM exam_event WHERE source_id=? "
                    "AND result_date IS NULL AND registration_start IS NOT NULL "
                    "AND registration_end IS NOT NULL AND exam_start IS NOT NULL",
                    (SOURCE_ID,),
                ).fetchone()[0], 15)


if __name__ == "__main__":
    unittest.main()
