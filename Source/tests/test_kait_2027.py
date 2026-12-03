"""Verify KAIT's pinned PDF, cross-year dates, PQI identity, and repeatable import."""

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from build_catalog import INSERT_QUALIFICATION, base_row, create_schema as create_catalog_schema
from build_exam_events import create_schema as create_event_schema
from import_kait_2027 import (
    EXPECTED, ISSUER, SOURCE_ID, build_events, catalog_identities, import_events,
    official_rows, parse_period,
)


class Kait2027Test(unittest.TestCase):
    def test_cross_year_period_and_weekday(self):
        self.assertEqual(
            parse_period("’26.12.28.(월) ~ 01.08.(금)"),
            ("2026-12-28", "2027-01-08"),
        )
        with self.assertRaisesRegex(ValueError, "weekday mismatch"):
            parse_period("’26.12.28.(화) ~ 01.08.(금)")

    def test_official_pdf_identity_and_idempotent_import(self):
        rows, excluded = official_rows()
        self.assertEqual(len(rows), 53)
        self.assertEqual(excluded, [])

        with tempfile.TemporaryDirectory() as directory:
            with closing(sqlite3.connect(Path(directory) / "test.sqlite3")) as connection:
                create_catalog_schema(connection)
                create_event_schema(connection)
                source = {"id": "test-private", "title": "test", "provider": "test",
                          "source_url": "https://example.org", "raw_path": "test",
                          "retrieved_at_kst": "2026-11-24", "source_modified_at": None,
                          "sha256": "test", "rows": 6}
                connection.execute(
                    "INSERT INTO source_dataset VALUES (?,?,?,?,?,?,?,?,?)",
                    (source["id"], source["title"], source["provider"], source["source_url"],
                     source["raw_path"], source["retrieved_at_kst"], source["source_modified_at"],
                     source["sha256"], source["rows"]),
                )
                for qid, (name, registration, _) in EXPECTED.items():
                    qualification = base_row(qid, "private", name, source, 1)
                    qualification.update(registration_number=registration,
                                         managing_body=ISSUER, status="등록완료")
                    connection.execute(INSERT_QUALIFICATION, qualification)

                identities = catalog_identities(connection)
                events = build_events(rows, identities)
                self.assertEqual(len(events), 53)
                linux_cross_year = [event for event in events
                                    if event["qualification_id"] == "P:2008-0268"
                                    and event["registration_start"] == "2026-12-28"]
                self.assertEqual(len(linux_cross_year), 1)
                self.assertEqual(linux_cross_year[0]["registration_end"], "2027-01-08")
                renamed = [event for event in events
                           if event["qualification_id"] == "P:2012-1136"]
                self.assertEqual(len(renamed), 8)
                self.assertTrue(all("AI광고마케팅전문가" in event["exam_title"]
                                    for event in renamed))
                self.assertEqual(renamed[0]["exam_start"], "2027-01-23")

                import_events(connection, events)
                import_events(connection, events)
                self.assertEqual(connection.execute(
                    "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,),
                ).fetchone()[0], 53)
                connection.execute(
                    "UPDATE qualification SET managing_body='다른기관' WHERE id='P:2012-1136'"
                )
                with self.assertRaisesRegex(ValueError, "identity changed"):
                    catalog_identities(connection)


if __name__ == "__main__":
    unittest.main()
