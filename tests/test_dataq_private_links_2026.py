"""Verify exact DataQ source-to-registration links without guessing dates."""

import sqlite3
import sys
import unittest
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import link_dataq_private_events_2026 as linker


def fixture() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.executescript("""
        CREATE TABLE source_dataset (id TEXT, provider TEXT, source_url TEXT);
        CREATE TABLE qualification (
            id TEXT, name TEXT, family TEXT, registration_number TEXT,
            managing_body TEXT, status TEXT
        );
        CREATE TABLE exam_event (
            id TEXT, source_id TEXT, schedule_year TEXT, qualification_name TEXT,
            phase TEXT, qualification_id TEXT, source_row INTEGER,
            exam_start TEXT, exam_end TEXT
        );
    """)
    connection.execute(
        "INSERT INTO source_dataset VALUES (?,?,?)",
        (linker.SOURCE_ID, "한국데이터산업진흥원", linker.SOURCE_URL),
    )
    for registration, name in linker.TARGETS.items():
        connection.execute(
            "INSERT INTO qualification VALUES (?,?,?,?,?,?)",
            (f"P:{registration}", name, "private", registration,
             linker.ISSUER, "등록완료"),
        )
    for index, (name, (_, phase)) in enumerate(linker.EXAMS.items(), start=1):
        connection.execute(
            "INSERT INTO exam_event VALUES (?,?,?,?,?,?,?,?,?)",
            (f"source:{index}", linker.SOURCE_ID, "2026", name, phase,
             None, index, "2026-12-01", "2026-12-01"),
        )
    return connection


class DataQPrivateLinkTests(unittest.TestCase):
    def test_official_2026_catalog_has_18_exact_unambiguous_rows(self):
        with closing(sqlite3.connect(linker.DB)) as connection:
            connection.row_factory = sqlite3.Row
            pending, audit = linker.prepare(connection)
        self.assertEqual(audit["source_event_count"], 18)
        self.assertEqual(len(pending) + audit["already_linked_count"], 18)
        self.assertEqual(set(audit["registration_to_qualification_id"]), set(linker.TARGETS))

    def test_apply_is_idempotent(self):
        with closing(fixture()) as connection:
            pending, audit = linker.prepare(connection)
            self.assertEqual(len(pending), 7)
            self.assertEqual(linker.apply(connection, pending), 7)
            pending_again, audit_again = linker.prepare(connection)
            self.assertEqual(pending_again, [])
            self.assertEqual(audit_again["already_linked_count"], 7)

    def test_rejects_wrong_issuer_or_phase(self):
        with closing(fixture()) as connection:
            connection.execute(
                "UPDATE qualification SET managing_body='다른 기관' WHERE registration_number='2011-0771'"
            )
            with self.assertRaises(ValueError):
                linker.prepare(connection)
        with closing(fixture()) as connection:
            connection.execute(
                "UPDATE exam_event SET phase='practical' WHERE qualification_name='SQL 개발자(SQLD)'"
            )
            with self.assertRaises(ValueError):
                linker.prepare(connection)


if __name__ == "__main__":
    unittest.main()
