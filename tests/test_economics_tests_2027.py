"""Check the issuer snapshots and PQI-safe 2027 TESAT/MK import."""

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from build_catalog import INSERT_QUALIFICATION, base_row, create_schema as create_catalog_schema
from build_exam_events import create_schema as create_event_schema
from import_economics_tests_2027 import (
    MK_QUALIFICATIONS, SOURCES, build_events, catalog_identities, import_events,
    mk_rows, tesat_rows,
)


class EconomicsTests2027Test(unittest.TestCase):
    def test_official_schedule_and_private_identity(self):
        rows = []
        for source_id in ("tesat-general-2027", "tesat-junior-2027"):
            rows.extend(tesat_rows(source_id, SOURCES[source_id]))
        rows.extend(mk_rows(SOURCES["maekyung-2027"]))
        self.assertEqual(len(rows), 22)

        with tempfile.TemporaryDirectory() as directory:
            with closing(sqlite3.connect(Path(directory) / "test.sqlite3")) as connection:
                create_catalog_schema(connection)
                create_event_schema(connection)
                source = {"id": "test-private", "title": "test", "provider": "test",
                          "source_url": "https://example.org", "raw_path": "test",
                          "retrieved_at_kst": "2026-11-24", "source_modified_at": None,
                          "sha256": "test", "rows": 4}
                connection.execute(
                    "INSERT INTO source_dataset VALUES (?,?,?,?,?,?,?,?,?)",
                    (source["id"], source["title"], source["provider"], source["source_url"],
                     source["raw_path"], source["retrieved_at_kst"], source["source_modified_at"],
                     source["sha256"], source["rows"]),
                )
                expected = {item["registration_number"]: (item["name"], item["issuer"])
                            for item in SOURCES.values() if "registration_number" in item}
                expected.update(MK_QUALIFICATIONS)
                for number, (name, issuer) in expected.items():
                    record = base_row(f"P:{number}", "private", name, source, 1)
                    record.update(registration_number=number, managing_body=issuer,
                                  status="등록완료")
                    connection.execute(INSERT_QUALIFICATION, record)

                grouped = build_events(rows, catalog_identities(connection))
                by_source = {source_id: {event["round_label"]: event for event in events}
                             for source_id, events in grouped.items()}
                self.assertEqual(by_source["tesat-general-2027"]["제111회"]["exam_start"],
                                 "2027-02-20")
                self.assertEqual(by_source["tesat-junior-2027"]["제47회"]["registration_start"],
                                 "2026-12-22")
                self.assertEqual(by_source["maekyung-2027"]["제119회"]["exam_start"],
                                 "2027-01-09")
                import_events(connection, grouped)
                import_events(connection, grouped)
                self.assertEqual(connection.execute(
                    "SELECT COUNT(*) FROM exam_event WHERE source_id IN "
                    "('tesat-general-2027','tesat-junior-2027','maekyung-2027')"
                ).fetchone()[0], 22)
                connection.execute("UPDATE qualification SET managing_body='다른 기관' "
                                   "WHERE id='P:2009-0342'")
                with self.assertRaisesRegex(ValueError, "no longer matches issuer"):
                    catalog_identities(connection)


if __name__ == "__main__":
    unittest.main()
