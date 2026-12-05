"""Frozen official sources and historical-only UI checks for two national exams."""

from __future__ import annotations

from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

from build_exam_events import create_schema
from import_national_empty_2026_20261206_agent import (
    KNA_ID, LAB_ID, checked_audit, import_events, make_events, verify_catalog,
)


ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "web"))
import server  # noqa: E402


class NationalEmpty2026Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.audit, cls.parsed = checked_audit()
        cls.events = make_events(cls.audit, cls.parsed)

    def test_originals_match_exact_written_stages(self) -> None:
        self.assertEqual(len(self.events), 4)
        self.assertEqual(
            [(event["qualification_id"], event["phase"], event["exam_start"],
              event["exam_start_time"], event["result_date"]) for event in self.events],
            [
                (KNA_ID, "written", "2026-07-05", "10:30", "2026-07-24"),
                (KNA_ID, "written", "2026-08-23", "10:30", "2026-09-18"),
                (LAB_ID, "written", "2026-07-11", "09:30", "2026-08-05"),
                (LAB_ID, "written", "2026-10-03", "09:30", "2026-11-09"),
            ],
        )
        self.assertEqual(
            [(event["registration_start"], event["registration_end"])
             for event in self.events],
            [("2026-05-06", "2026-05-15"), ("2026-05-06", "2026-05-15"),
             ("2026-05-04", "2026-05-15"), ("2026-08-31", "2026-09-11")],
        )
        self.assertTrue(all(event["exam_start"] < "2026-12-06" for event in self.events))

    def test_catalog_identities_and_duplicate_guard(self) -> None:
        with closing(sqlite3.connect(f"file:{(ROOT / 'catalog.sqlite3').resolve()}?mode=ro", uri=True)) as db:
            verify_catalog(db, self.audit, self.events)

    def test_temporary_import_is_idempotent_and_past_only(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with closing(sqlite3.connect(Path(directory) / "national.sqlite3")) as db:
                db.row_factory = sqlite3.Row
                db.execute(
                    "CREATE TABLE source_dataset(id TEXT PRIMARY KEY,title TEXT NOT NULL,"
                    "provider TEXT NOT NULL,source_url TEXT NOT NULL,raw_path TEXT NOT NULL,"
                    "retrieved_at_kst TEXT NOT NULL,source_modified_at TEXT,"
                    "sha256 TEXT NOT NULL,raw_row_count INTEGER NOT NULL)"
                )
                db.execute(
                    "CREATE TABLE qualification(id TEXT PRIMARY KEY,name TEXT,"
                    "family TEXT,managing_body TEXT,website TEXT)"
                )
                create_schema(db)
                for entry in self.audit["qualifications"]:
                    db.execute("INSERT INTO qualification(id,name,family,managing_body) "
                               "VALUES (?,?,?,?)",
                               (entry["qualification_id"], entry["name"],
                                "national_professional", entry["managing_body"]))
                import_events(db, self.audit, self.events)
                import_events(db, self.audit, self.events)
                self.assertEqual(db.execute("SELECT count(*) FROM exam_event").fetchone()[0], 4)
                self.assertEqual(db.execute("SELECT count(*) FROM source_dataset").fetchone()[0], 2)
                for entry in self.audit["qualifications"]:
                    qid = entry["qualification_id"]
                    with self.subTest(qualification=qid):
                        self.assertEqual(db.execute(
                            "SELECT count(*) FROM exam_event WHERE qualification_id=?",
                            (qid,),
                        ).fetchone()[0], 2)
                        with patch.object(server, "date_today", return_value="2026-12-06"):
                            self.assertIsNone(server.next_saved_event(db, qid))
                            item = {
                                "id": qid, "name": entry["name"],
                                "family": "national_professional",
                                "managing_body": entry["managing_body"],
                                "website": None,
                            }
                            server.apply_schedule_lookup(db, item, None, None)
                        self.assertIsNone(item["next_exam_start"])
                        self.assertTrue(item["has_schedule"])
                        self.assertNotEqual(item["schedule_lookup"]["status"], "stored")


if __name__ == "__main__":
    unittest.main()
