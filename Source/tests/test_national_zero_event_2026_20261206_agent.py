"""Official-source checks for the 2026 보세사 and 무대예술전문인 backfill."""

import sqlite3
import unittest

from build_exam_events import INSERT_EVENT, create_schema, empty_event
from import_national_zero_event_2026_20261206_agent import (
    CUSTOMS_SOURCE, STAGE_SOURCE, published_acquisition_evidence, build_events, customs_row, import_events,
    theater_rows, verify_snapshots,
)


def memory_catalog():
    connection = sqlite3.connect(":memory:")
    connection.execute("PRAGMA foreign_keys=ON")
    connection.executescript("""
        CREATE TABLE qualification (
            id TEXT PRIMARY KEY, name TEXT, family TEXT, managing_body TEXT
        );
        CREATE TABLE source_dataset (
            id TEXT PRIMARY KEY, title TEXT, provider TEXT,
            source_url TEXT, raw_path TEXT, retrieved_at_kst TEXT,
            source_modified_at TEXT, sha256 TEXT, raw_row_count INTEGER
        );
    """)
    connection.executemany(
        "INSERT INTO qualification VALUES (?,?,?,?)",
        [
            ("NP:무대예술전문인", "무대예술전문인", "national_professional", "국립중앙극장"),
            ("NP:보세사", "보세사", "national_professional", "한국관세물류협회"),
            ("NP:다른자격", "다른자격", "national_professional", "다른기관"),
        ],
    )
    create_schema(connection)
    connection.execute("INSERT INTO source_dataset (id) VALUES ('unrelated')")
    unrelated = empty_event("unrelated:1", "unrelated", 1, "다른자격", {})
    unrelated.update(qualification_id="NP:다른자격", exam_start="2026-12-15")
    connection.execute(INSERT_EVENT, unrelated)
    return connection


class NationalZeroEvent2026Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        verify_snapshots()
        cls.stage = theater_rows()
        cls.customs = customs_row()
        cls.events = build_events(cls.stage, cls.customs)

    def test_government_acquisition_evidence_is_not_conflated(self):
        self.assertEqual(published_acquisition_evidence(), {
            "stage_2018_sound_holders": 1892,
            "stage_2018_field_total_holders": 4564,
            "stage_2014_2025_certificates_issued": 3854,
            "bonded_2025_credential_acquirers": 1073,
        })

    def test_exact_official_dates_and_stages(self):
        self.assertEqual(len(self.stage), 10)
        self.assertEqual(len(self.events), 11)
        self.assertEqual(self.stage[0]["phase"], "written")
        self.assertEqual(self.stage[0]["exam_date"], "2026-05-31")
        self.assertEqual(self.stage[0]["registration_start"], "2026-04-27")
        self.assertEqual(self.stage[0]["result_date"], "2026-06-19")
        self.assertEqual(len([row for row in self.stage if row["phase"] == "practical"]), 9)
        self.assertEqual(self.stage[-1]["field"], "무대기계")
        self.assertEqual(self.stage[-1]["grade"], 1)
        self.assertEqual(self.stage[-1]["exam_date"], "2026-08-13")
        self.assertEqual(self.customs["registration_start"], "2026-04-06")
        self.assertEqual(self.customs["registration_end"], "2026-04-17")
        self.assertEqual(self.customs["exam_date"], "2026-07-04")
        self.assertEqual(self.customs["result_date"], "2026-08-12")
        self.assertTrue(all(e["exam_start"] < "2026-12-06" for e in self.events))
        self.assertEqual({e["qualification_id"] for e in self.events},
                         {"NP:무대예술전문인", "NP:보세사"})

    def test_import_is_idempotent_and_preserves_other_events(self):
        with memory_catalog() as connection:
            before = connection.execute(
                "SELECT * FROM exam_event WHERE id='unrelated:1'"
            ).fetchone()
            first = import_events(connection, self.events)
            self.assertEqual(first["before"], 1)
            self.assertEqual(first["after"], 12)
            self.assertEqual(first["inserted"], 11)
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (STAGE_SOURCE,)
            ).fetchone()[0], 10)
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (CUSTOMS_SOURCE,)
            ).fetchone()[0], 1)
            self.assertEqual(connection.execute(
                "SELECT registration_start,registration_end,exam_start,result_date "
                "FROM exam_event WHERE source_id=?", (CUSTOMS_SOURCE,)
            ).fetchone(), ("2026-04-06", "2026-04-17", "2026-07-04", "2026-08-12"))
            second = import_events(connection, self.events)
            self.assertEqual(second["before"], 12)
            self.assertEqual(second["after"], 12)
            self.assertEqual(second["replaced"], 11)
            self.assertEqual(connection.execute(
                "SELECT * FROM exam_event WHERE id='unrelated:1'"
            ).fetchone(), before)
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_other_source_same_exam_is_rejected(self):
        with memory_catalog() as connection:
            other = empty_event("unrelated:bonded", "unrelated", 2, "보세사", {})
            other.update(qualification_id="NP:보세사", exam_start="2026-07-04")
            connection.execute(INSERT_EVENT, other)
            with self.assertRaisesRegex(ValueError, "Another source"):
                import_events(connection, self.events)
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM exam_event WHERE source_id IN (?,?)",
                (STAGE_SOURCE, CUSTOMS_SOURCE),
            ).fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
