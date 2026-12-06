"""Verify that KPC PDF dates and PQI identities import without touching the live DB."""

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from build_catalog import INSERT_QUALIFICATION, base_row, create_schema as create_catalog_schema
from build_exam_events import create_schema as create_event_schema
from import_kpc_2027 import (
    EXPECTED_NAMES, SOURCE_ID, build_events, catalog_matches, import_events,
    pdf_tables,
)


class Kpc2027Test(unittest.TestCase):
    def test_official_pdf_and_separate_import(self):
        records = pdf_tables()
        self.assertEqual(len(records), 84)
        self.assertTrue(all(row["exam_date"].startswith("2027-") for row in records))

        with tempfile.TemporaryDirectory() as directory:
            with closing(sqlite3.connect(Path(directory) / "test.sqlite3")) as connection:
                create_catalog_schema(connection)
                create_event_schema(connection)
                source = {"id": "test-private", "title": "test", "provider": "test",
                          "source_url": "https://example.org", "raw_path": "test",
                          "retrieved_at_kst": "2026-11-24", "source_modified_at": None,
                          "sha256": "test", "rows": 15}
                connection.execute(
                    "INSERT INTO source_dataset VALUES (?,?,?,?,?,?,?,?,?)",
                    (source["id"], source["title"], source["provider"], source["source_url"],
                     source["raw_path"], source["retrieved_at_kst"], source["source_modified_at"],
                     source["sha256"], source["rows"]),
                )
                for number, name in EXPECTED_NAMES.items():
                    row = base_row(f"P:{number}", "private", name, source, 1)
                    row.update(registration_number=number, managing_body="한국생산성본부",
                               status="등록완료")
                    connection.execute(INSERT_QUALIFICATION, row)

                matches = catalog_matches(connection)
                events = build_events(records, matches)
                self.assertEqual(len(matches), 15)
                self.assertEqual(len(events), 104)
                self.assertFalse({"P:2025-006210", "P:2025-007004"}
                                 & {e["qualification_id"] for e in events})
                by_id = {event["id"]: event for event in events}
                first_itq = by_id[f"{SOURCE_ID}:2008-0191:1:1:1"]
                self.assertEqual(first_itq["registration_start"], "2026-12-03")
                self.assertEqual(first_itq["exam_start"], "2027-01-09")
                special_itq = by_id[f"{SOURCE_ID}:2008-0191:1:2:13"]
                self.assertEqual(special_itq["exam_kind"], "특별시험")
                self.assertEqual(special_itq["exam_start"], "2027-02-28")
                last_gtq = by_id[f"{SOURCE_ID}:2008-0192:2:1:12"]
                self.assertEqual(last_gtq["result_date"], "2028-01-07")

                with self.assertRaisesRegex(ValueError, "KPC AI import held"):
                    import_events(connection, [*events, {**events[0],
                                                        "qualification_id": "P:2025-006210"}], len(records))
                with self.assertRaisesRegex(ValueError, "KPC AI import held"):
                    import_events(connection, [*events, {**events[0],
                                                        "qualification_id": "P:2025-007004"}], len(records))
                import_events(connection, events, len(records))
                import_events(connection, events, len(records))
                self.assertEqual(connection.execute(
                    "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,)
                ).fetchone()[0], 104)

                connection.execute(
                    "UPDATE qualification SET managing_body='다른기관' WHERE id='P:2008-0191'"
                )
                with self.assertRaisesRegex(ValueError, "no longer matches"):
                    catalog_matches(connection)


if __name__ == "__main__":
    unittest.main()
