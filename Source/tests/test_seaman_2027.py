"""Check that the 2027 aquatic-disease exam matches its issuer snapshot."""

import hashlib
import json
import sqlite3
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from collect_seaman_2027 import DB, SNAPSHOT, SOURCE_ID, NOTICE_URL


class Seaman2027Tests(unittest.TestCase):
    def test_official_notice_snapshot_and_db_event(self):
        data = SNAPSHOT.read_bytes()
        snapshot = json.loads(data)
        self.assertIn("2027. 1. 30.(토)", snapshot["raw_notice_text"])
        self.assertIn("2027. 1. 11.(월)", snapshot["raw_notice_text"])
        with sqlite3.connect(DB) as connection:
            source = connection.execute(
                "SELECT sha256,raw_row_count FROM source_dataset WHERE id=?",
                (SOURCE_ID,),
            ).fetchone()
            rows = connection.execute(
                "SELECT qualification_id,source_record_url,registration_start,"
                "registration_end,exam_start,exam_end,result_date FROM exam_event "
                "WHERE source_id=?", (SOURCE_ID,),
            ).fetchall()
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertEqual(source, (hashlib.sha256(data).hexdigest(), 1))
        self.assertEqual(rows, [("NP:수산질병관리사", NOTICE_URL,
                                 "2027-01-11", "2027-01-13",
                                 "2027-01-30", "2027-01-30", "2027-02-04")])


if __name__ == "__main__":
    unittest.main()
