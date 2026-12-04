"""Focused checks for the archived KAIT December 2026 exam schedule."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import date
from pathlib import Path

import import_kait_2026_dec19 as kait


class KaitDecemberExamTests(unittest.TestCase):
    def test_exact_issuer_rows_and_year_boundary(self):
        events = kait.build_events()
        self.assertEqual(len(events), 4)
        self.assertEqual({event["qualification_id"] for event in events}, kait.IMPORT_IDS)
        self.assertEqual(len(kait.DEFERRED_ACQUISITIONS), 4)
        for event in events:
            if event["qualification_id"] == "P:2008-0268":
                self.assertEqual(event["exam_start"], "2026-12-12")
                self.assertEqual(event["result_date"], "2026-12-31")
            else:
                self.assertEqual(event["exam_start"], "2026-12-19")
                self.assertEqual(event["result_date"], "2027-01-08")
            self.assertLess(event["registration_end"], event["exam_start"])
            self.assertLess(event["exam_start"], event["result_date"])
            self.assertEqual(date.fromisoformat(event["exam_start"]).weekday(), 5)
        by_id = {event["qualification_id"]: event for event in events}
        for qid, event in by_id.items():
            self.assertEqual(event["qualification_type"],
                             "공인민간자격" if qid in kait.ACCREDITED_IDS else "등록민간자격")
        self.assertEqual(by_id["P:2024-001939"]["round_label"], "2612회, 2급")
        self.assertEqual(by_id["P:2008-0265"]["round_label"], "2612회, 초급/중급/고급")
        self.assertEqual(by_id["P:2012-1136"]["round_label"], "2604회, 1급")
        self.assertEqual(by_id["P:2008-0268"]["round_label"], "2604회, 2급, 2차")

    def test_import_is_idempotent_and_does_not_change_other_events(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "catalog.sqlite3"
            with closing(sqlite3.connect(kait.DATABASE, timeout=60)) as source, closing(sqlite3.connect(target)) as destination:
                source.backup(destination)
            events = kait.build_events()
            ids = tuple(source["id"] for source in kait.ACTIVE_SOURCES)
            with closing(sqlite3.connect(target)) as connection:
                connection.execute("PRAGMA foreign_keys=ON")
                unrelated_before = connection.execute(
                    "SELECT COUNT(*), GROUP_CONCAT(id) FROM exam_event "
                    "WHERE source_id NOT IN (?, ?, ?, ?)", ids,
                ).fetchone()
                old = connection.execute(
                    "SELECT COUNT(*) FROM exam_event WHERE source_id IN (?, ?, ?, ?)", ids,
                ).fetchone()[0]
                total_before = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
                first = kait.import_events(connection, events)
                second = kait.import_events(connection, events)
                unrelated_after = connection.execute(
                    "SELECT COUNT(*), GROUP_CONCAT(id) FROM exam_event "
                    "WHERE source_id NOT IN (?, ?, ?, ?)", ids,
                ).fetchone()
                self.assertEqual(first["events_after"], total_before - old + 4)
                self.assertEqual(second["events_before"], second["events_after"])
                self.assertEqual(unrelated_before, unrelated_after)
                self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])


if __name__ == "__main__":
    unittest.main()
