"""Check exact KAEIA round 50 identity, dates, stages, and result omission."""

from __future__ import annotations

import hashlib
import sqlite3
import unittest

import import_kaeia_erp_2027_round50_child as source


class KaeiaRound50Tests(unittest.TestCase):
    def test_official_notice_and_catalog_identity(self) -> None:
        self.assertEqual(
            hashlib.sha256(source.NOTICE.read_bytes()).hexdigest(),
            source.EXPECTED_SHA256,
        )
        rows = source.official_rows()
        self.assertEqual(len(rows), 4)
        self.assertEqual({(r["grade"], r["phase"]) for r in rows}, {
            ("1급", "written"), ("1급", "practical"),
            ("2급", "written"), ("2급", "practical"),
        })
        self.assertEqual({r["exam_start"] for r in rows}, {"2027-01-10"})
        self.assertEqual({r["registration_start"] for r in rows}, {"2026-12-01"})
        self.assertEqual({r["registration_end"] for r in rows}, {"2026-12-10"})
        self.assertEqual({r["result_date"] for r in rows}, {None})
        with sqlite3.connect(f"file:{source.ROOT / 'catalog.sqlite3'}?mode=ro", uri=True) as db:
            identity = source.catalog_identity(db)
        events = source.build_events(rows, identity)
        self.assertEqual({e["qualification_id"] for e in events}, {"P:2018-003772"})
        self.assertEqual({e["result_date"] for e in events}, {None})
        self.assertEqual({e["source_record_url"] for e in events}, {source.SOURCE_URL})
        self.assertEqual({e["exam_start_time"] for e in events}, {"09:30", "10:40"})


if __name__ == "__main__":
    unittest.main()
