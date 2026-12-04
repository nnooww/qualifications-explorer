"""Focused evidence and database checks for the KCA 2026 fourth round."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import date
from pathlib import Path

import import_kca_2026_dec18_results as kca


class KcaDecemberResultTests(unittest.TestCase):
    def test_official_evidence_and_past_exam_future_result(self):
        kca.verify_official_plan()
        counts = kca.official_final_pass_counts()
        self.assertEqual({qid: data["four_year_sum"] for qid, data in counts.items()}, {
            "LAW2026:377": 3088,
            "LAW2026:389": 2858,
            "LAW2026:382": 1176,
        })
        acquired = kca.official_cumulative_acquisitions()
        self.assertEqual({qid: data["cumulative_acquired_through_2024"] for qid, data in acquired.items()}, {
            "LAW2026:377": 5589,
            "LAW2026:389": 21683,
            "LAW2026:382": 39599,
        })
        events = kca.build_events()
        self.assertEqual(len(events), 3)
        self.assertEqual({event["qualification_id"] for event in events}, set(counts))
        for event in events:
            self.assertEqual(event["qualification_type"], "국가기술자격")
            self.assertEqual(event["round_label"], "제4회")
            self.assertEqual(event["phase"], "practical")
            self.assertEqual((event["registration_start"], event["registration_end"]),
                             ("2026-10-19", "2026-10-22"))
            self.assertEqual((event["exam_start"], event["exam_end"]),
                             ("2026-11-14", "2026-11-29"))
            self.assertEqual(event["result_date"], "2026-12-18")
            self.assertLess(event["exam_start"], date(2026, 12, 5).isoformat())
            self.assertGreater(event["result_date"], date(2026, 12, 5).isoformat())

    def test_idempotent_import_preserves_all_unrelated_events(self):
        with tempfile.TemporaryDirectory() as directory:
            copied_catalog = Path(directory) / "catalog.sqlite3"
            with closing(sqlite3.connect(f"file:{kca.DATABASE}?mode=ro", uri=True, timeout=60)) as source:
                with closing(sqlite3.connect(copied_catalog)) as target:
                    source.backup(target)
            events = kca.build_events()
            with closing(sqlite3.connect(copied_catalog)) as connection:
                connection.execute("PRAGMA foreign_keys=ON")
                existing = connection.execute(
                    "SELECT COUNT(*) FROM exam_event WHERE source_id=?",
                    (kca.SOURCE["id"],),
                ).fetchone()[0]
                before = connection.execute(
                    "SELECT id, exam_start, result_date FROM exam_event WHERE source_id<>? ORDER BY id",
                    (kca.SOURCE["id"],),
                ).fetchall()
                first = kca.import_events(connection, events)
                second = kca.import_events(connection, events)
                after = connection.execute(
                    "SELECT id, exam_start, result_date FROM exam_event WHERE source_id<>? ORDER BY id",
                    (kca.SOURCE["id"],),
                ).fetchall()
                self.assertEqual(first["events_after"], first["events_before"] - existing + len(events))
                self.assertEqual(second["events_before"], second["events_after"])
                self.assertEqual(before, after)
                self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])


if __name__ == "__main__":
    unittest.main()
