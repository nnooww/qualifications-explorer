"""KIDI annual schedule evidence and next-date regression check."""

from __future__ import annotations

import sqlite3
import sys
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "web"))

from build_exam_events import create_schema  # noqa: E402
from import_kidi_insurance_2026 import build_events, import_events, official_rows  # noqa: E402
import server  # noqa: E402


class KidiInsuranceTest(unittest.TestCase):
    def test_import_is_idempotent_in_an_empty_catalog(self):
        events = build_events(official_rows())
        connection = sqlite3.connect(":memory:")
        self.addCleanup(connection.close)
        connection.execute(
            "CREATE TABLE qualification (id TEXT PRIMARY KEY, name TEXT, family TEXT)"
        )
        connection.execute(
            "CREATE TABLE source_dataset (id TEXT PRIMARY KEY, title TEXT, provider TEXT, "
            "source_url TEXT, raw_path TEXT, retrieved_at_kst TEXT, "
            "source_modified_at TEXT, sha256 TEXT, raw_row_count INTEGER)"
        )
        create_schema(connection)
        for name in ("보험계리사", "보험중개사", "손해사정사"):
            connection.execute(
                "INSERT INTO qualification VALUES (?, ?, ?)",
                (f"NP:{name}", name, "national_professional"),
            )
        import_events(connection, events)
        import_events(connection, events)
        self.assertEqual(
            connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0], 6
        )
        self.assertEqual(
            connection.execute("SELECT raw_row_count FROM source_dataset").fetchone()[0], 6
        )

    def test_historical_dates_do_not_become_next_exam(self):
        rows = official_rows()
        events = build_events(rows)
        self.assertEqual(len(events), 6)
        self.assertEqual({event["qualification_id"] for event in events}, {
            "NP:보험계리사", "NP:보험중개사", "NP:손해사정사",
        })
        self.assertEqual(max(event["exam_end"] for event in events), "2026-11-15")

        connection = sqlite3.connect(":memory:")
        self.addCleanup(connection.close)
        connection.row_factory = sqlite3.Row
        connection.execute("CREATE TABLE source_dataset (id TEXT PRIMARY KEY, source_url TEXT)")
        connection.execute(
            "CREATE TABLE exam_event (qualification_id TEXT, exam_start TEXT, "
            "exam_end TEXT, phase TEXT, phase_raw TEXT, exam_title TEXT, "
            "round_label TEXT, schedule_year TEXT, source_id TEXT, result_date TEXT)"
        )
        connection.execute(
            "INSERT INTO source_dataset VALUES (?, ?)",
            (events[0]["source_id"], events[0]["source_record_url"]),
        )
        for event in events:
            connection.execute(
                "INSERT INTO exam_event VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                tuple(event[key] for key in (
                    "qualification_id", "exam_start", "exam_end", "phase",
                    "phase_raw", "exam_title", "round_label", "schedule_year",
                    "source_id", "result_date",
                )),
            )
        with patch.object(server, "date_today", return_value="2026-12-01"):
            for qualification_id in {event["qualification_id"] for event in events}:
                self.assertIsNone(server.next_saved_event(connection, qualification_id))


if __name__ == "__main__":
    unittest.main()
