"""Verify the official Kuksiwon snapshot and its imported 2027 events."""

import hashlib
import json
import sqlite3
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from collect_kuksiwon_2027 import DATABASE, SNAPSHOT, SOURCE_ID, period


class Kuksiwon2027Tests(unittest.TestCase):
    def test_abbreviated_official_date_ranges(self):
        self.assertEqual(
            period("- 2027. 1. 7.(목) ~ 8.(금)", year=2027),
            ("2027-01-07", "2027-01-08"),
        )
        self.assertEqual(
            period("인터넷 접수 : 2026. 10. 13.(화) ~ 10. 20.(화)"),
            ("2026-10-13", "2026-10-20"),
        )

    @unittest.skipUnless(DATABASE.exists() and SNAPSHOT.exists(),
                         "Official snapshot has not been imported")
    def test_saved_rows_match_official_snapshot(self):
        snapshot_bytes = SNAPSHOT.read_bytes()
        records = json.loads(snapshot_bytes)["records"]
        with sqlite3.connect(DATABASE) as connection:
            source = connection.execute(
                "SELECT sha256, raw_row_count FROM source_dataset WHERE id=?",
                (SOURCE_ID,),
            ).fetchone()
            self.assertIsNotNone(source)
            self.assertEqual(source[0], hashlib.sha256(snapshot_bytes).hexdigest())
            self.assertEqual(source[1], len(records))
            events = connection.execute(
                "SELECT source_row, source_record_url, qualification_id, phase, "
                "registration_start, registration_end, exam_start, exam_end, "
                "result_date FROM exam_event WHERE source_id=? ORDER BY source_row",
                (SOURCE_ID,),
            ).fetchall()
            self.assertEqual(len(events), len(records))
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
        for index, (event, record) in enumerate(zip(events, records), start=1):
            self.assertEqual(event[0], index)
            self.assertEqual(event[1], record["url"])
            self.assertTrue(event[2])
            self.assertEqual(event[3], record["phase"])
            self.assertEqual(event[4:9], tuple(record[field] for field in (
                "registration_start", "registration_end", "exam_start",
                "exam_end", "result_date")))
            self.assertTrue(event[6].startswith("2027-"))


if __name__ == "__main__":
    unittest.main()
