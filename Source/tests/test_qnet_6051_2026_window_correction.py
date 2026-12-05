"""Focused checks for the Q-Net item 6051 practical-window correction."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
import hashlib
import json
from contextlib import closing
from pathlib import Path

import import_qnet_6051_2026_window_correction as correction
from audit_qnet_11_no_future_20261205 import (
    calendar_text, professional_non_operation_evidence,
)


class Qnet6051WindowCorrectionTests(unittest.TestCase):
    def test_eleven_item_audit_keeps_unavailable_page_separate(self):
        audit = json.loads((correction.ROOT / "audit_qnet_11_no_future_20261205.json")
                           .read_text(encoding="utf-8"))
        self.assertEqual(len(audit["items"]), 11)
        extracted = [item for item in audit["items"]
                     if item["state"] == "calendar_extracted"]
        self.assertEqual(len(extracted), 10)
        for item in extracted:
            raw = (correction.ROOT / item["raw_path"]).read_bytes()
            self.assertEqual(hashlib.sha256(raw).hexdigest(), item["sha256"])
            self.assertIn("2026년", calendar_text(raw))
            self.assertNotIn("2027년", calendar_text(raw))
            self.assertEqual(item["year_2027_status"],
                             "not_published_on_checked_item_calendar")
        unavailable = next(item for item in audit["items"]
                           if item["qualification_id"] == "NP:소방안전교육사")
        self.assertEqual(unavailable["state"], "calendar_not_extracted")
        self.assertEqual(unavailable["year_2027_status"],
                         "official_preannouncement_not_operated")
        self.assertEqual(unavailable["professional_preannouncement_url"],
                         professional_non_operation_evidence()["professional_preannouncement_url"])

    def test_archived_official_calendar_matches_exact_2026_round(self):
        calendar = correction.verified_calendar()
        self.assertIn("2026년 정기 기능사 4회", calendar)
        self.assertIn("2026.11.14 ~ 2026.12.05", calendar)
        self.assertIn("2026.12.11", calendar)
        self.assertNotIn("2027년", calendar)

    def test_only_existing_practical_window_end_changes_and_reimport_is_noop(self):
        with tempfile.TemporaryDirectory() as directory:
            copied = Path(directory) / "catalog.sqlite3"
            with closing(sqlite3.connect(f"file:{correction.DATABASE}?mode=ro", uri=True, timeout=60)) as source:
                with closing(sqlite3.connect(copied)) as target:
                    source.backup(target)
            with closing(sqlite3.connect(copied)) as connection:
                connection.execute("PRAGMA foreign_keys=ON")
                existing = correction.event_row(connection)
                # The shared catalog may already have received this correction.
                # Restore the known legacy state in the isolated copy so the
                # first import always tests a real correction.
                if existing["source_id"] == correction.SOURCE_ID:
                    with connection:
                        connection.execute(
                            "UPDATE exam_event SET source_id=?, exam_end=?, exam_date_raw=? WHERE id=?",
                            (correction.OLD_SOURCE_ID, correction.OLD_END,
                             "20261114 ~ 20261202", correction.EVENT_ID),
                        )
                        connection.execute(
                            "DELETE FROM source_dataset WHERE id=?", (correction.SOURCE_ID,)
                        )
                before = correction.event_row(connection)
                correction.verify_event(before)
                total_before = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
                other_id = "qnet-legacy-2026:2108:1:practical_or_oral"
                other_before = connection.execute(
                    "SELECT source_id, exam_start, exam_end, result_date FROM exam_event WHERE id=?",
                    (other_id,),
                ).fetchone()
                self.assertIsNotNone(other_before)
                other_before = tuple(other_before)

                self.assertTrue(correction.import_correction(connection))
                after = correction.event_row(connection)
                self.assertEqual(after["qualification_id"], before["qualification_id"])
                self.assertEqual(after["exam_title"], before["exam_title"])
                self.assertEqual(after["round_label"], before["round_label"])
                self.assertEqual(after["exam_start"], before["exam_start"])
                self.assertEqual(after["result_date"], before["result_date"])
                self.assertEqual(after["exam_end"], correction.CORRECT_END)
                self.assertEqual(after["source_id"], correction.SOURCE_ID)
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0], total_before)
                self.assertEqual(tuple(connection.execute(
                    "SELECT source_id, exam_start, exam_end, result_date FROM exam_event WHERE id=?",
                    (other_id,),
                ).fetchone()), other_before)
                self.assertFalse(correction.import_correction(connection))
                self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])


if __name__ == "__main__":
    unittest.main()
