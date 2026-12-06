"""Independent checks for the KITA 2026 historical exam notices."""

import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from build_exam_events import create_schema  # noqa: E402
import import_kita_trade_2026_65_66_agent as kita  # noqa: E402


class KitaTradeHistoryTest(unittest.TestCase):
    def test_official_notices_have_distinct_verified_rounds(self):
        _, rows = kita.read_official_notices()
        self.assertEqual([row["round"] for row in rows], [65, 66])
        self.assertEqual([row["exam_date"] for row in rows], ["2026-03-28", "2026-07-25"])
        self.assertEqual([row["result_date"] for row in rows], ["2026-04-03", "2026-07-31"])
        self.assertTrue(all(row["result_status"] == "issuer_scheduled_announcement" for row in rows))

    def test_import_is_idempotent_and_keeps_grades_separate(self):
        c = sqlite3.connect(":memory:")
        c.execute("""CREATE TABLE source_dataset (
            id TEXT PRIMARY KEY,title TEXT NOT NULL,provider TEXT NOT NULL,
            source_url TEXT NOT NULL,raw_path TEXT NOT NULL,retrieved_at_kst TEXT NOT NULL,
            source_modified_at TEXT,sha256 TEXT NOT NULL,raw_row_count INTEGER NOT NULL
        )""")
        c.execute("""CREATE TABLE qualification (
            id TEXT PRIMARY KEY,family TEXT,name TEXT,grade TEXT,managing_body TEXT,
            status TEXT,registration_number TEXT
        )""")
        c.execute("""INSERT INTO qualification VALUES
            ('P:2008-0013','private','국제무역사','1급,2급','한국무역협회','등록완료','2008-0013')""")
        create_schema(c)
        snapshot, rows = kita.read_official_notices()
        kita.check_catalog_identity(c)
        events = kita.build_events(rows)
        for _ in range(2):
            kita.import_events(c, snapshot, events)
        result = c.execute("SELECT id,registration_start,exam_start,result_date,raw_payload_json "
                           "FROM exam_event ORDER BY exam_start").fetchall()
        self.assertEqual(len(result), 2)
        self.assertEqual([(r[1], r[2], r[3]) for r in result], [
            ("2026-03-02", "2026-03-28", "2026-04-03"),
            ("2026-06-29", "2026-07-25", "2026-07-31"),
        ])
        self.assertTrue(all("first-grade" in r[0] for r in result))
        self.assertTrue(all(json.loads(r[4])["result_notice_url"].startswith("https://newtradecampus.kita.net/") for r in result))
        c.close()

    def test_snapshot_tampering_fails_closed(self):
        with tempfile.TemporaryDirectory() as folder:
            altered = Path(folder) / "altered.json"
            altered.write_bytes(kita.RAW.read_bytes() + b" ")
            with patch.object(kita, "RAW", altered):
                with self.assertRaisesRegex(ValueError, "source snapshot changed"):
                    kita.read_official_notices()


if __name__ == "__main__":
    unittest.main()
