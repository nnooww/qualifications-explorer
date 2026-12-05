"""Focused source, issuer, duplicate, and idempotency checks for two AI rounds."""

from __future__ import annotations

import sqlite3
import unittest

from build_exam_events import INSERT_EVENT, create_schema, empty_event
from import_kpc_2026_dec_ai_it import (
    SOURCE_ID, SPECS, build_events, import_events, pqi_identity,
    source_rows, verify_catalog,
)


class KpcDecemberAiItTests(unittest.TestCase):
    def test_official_rows_and_registration_identity(self) -> None:
        rows = source_rows()
        self.assertEqual(set(rows), set(SPECS))
        self.assertTrue(all(row[1:] == ("11.18 ~ 11.25", "12.19", "27.1.8")
                            for row in rows.values()))
        evidence = pqi_identity()
        self.assertEqual({x["issuer"] for x in evidence.values()}, {"한국생산성본부"})
        self.assertTrue(all(x["cumulative_unique_holders"] is None
                            for x in evidence.values()))
        events, _ = build_events()
        self.assertEqual(len(events), 2)
        self.assertEqual({e["exam_start"] for e in events}, {"2026-12-19"})
        self.assertEqual({e["result_date"] for e in events}, {"2027-01-08"})

    def test_existing_items_only_and_idempotent_import(self) -> None:
        with sqlite3.connect(":memory:") as connection:
            connection.executescript("""
                CREATE TABLE qualification (
                    id TEXT PRIMARY KEY, name TEXT, family TEXT,
                    managing_body TEXT, status TEXT, registration_number TEXT);
                CREATE TABLE source_dataset (
                    id TEXT PRIMARY KEY, title TEXT, provider TEXT,
                    source_url TEXT, raw_path TEXT, retrieved_at_kst TEXT,
                    source_modified_at TEXT, sha256 TEXT, raw_row_count INTEGER);
            """)
            create_schema(connection)
            connection.execute(
                "INSERT INTO source_dataset(id) VALUES ('existing-kpc-2027')")
            for qid, spec in SPECS.items():
                connection.execute("INSERT INTO qualification VALUES (?,?,?,?,?,?)",
                                   (qid, spec["name"], "private", "한국생산성본부",
                                    "등록완료", qid[2:]))
                existing = empty_event(f"existing-2027:{qid}", "existing-kpc-2027",
                                       1, spec["name"], {})
                existing.update(qualification_id=qid, exam_start="2027-02-27",
                                exam_end="2027-02-27")
                connection.execute(INSERT_EVENT, existing)
            events, _ = build_events()
            verify_catalog(connection, events)
            for _ in range(2):
                import_events(connection, events)
                self.assertEqual(connection.execute(
                    "SELECT COUNT(*) FROM exam_event WHERE source_id=?",
                    (SOURCE_ID,)).fetchone()[0], 2)
                self.assertEqual(connection.execute(
                    "SELECT COUNT(*) FROM exam_event").fetchone()[0], 4)
            duplicate = empty_event("duplicate", "existing-kpc-2027", 2,
                                    SPECS["P:2025-007004"]["name"], {})
            duplicate.update(qualification_id="P:2025-007004",
                             exam_start="2026-12-19", exam_end="2026-12-19")
            connection.execute(INSERT_EVENT, duplicate)
            with self.assertRaisesRegex(ValueError, "already saved elsewhere"):
                verify_catalog(connection, events)


if __name__ == "__main__":
    unittest.main()
