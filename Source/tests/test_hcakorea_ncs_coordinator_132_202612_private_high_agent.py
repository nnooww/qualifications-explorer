"""Independent checks for the HCA NCS coordinator online round 132."""

import sqlite3
import unittest
from contextlib import closing

from build_exam_events import INSERT_EVENT, create_schema, empty_event
from import_hcakorea_ncs_coordinator_132_202612_private_high_agent import (
    ACQUISITION_SOURCE_ID, APPLICATIONS_URL, EVENT_ID, NAME, PQI_URL,
    QID, SOURCE_ID, build_event, import_event, verify_official_sources,
)


def memory_catalog() -> sqlite3.Connection:
    db = sqlite3.connect(":memory:")
    db.execute("PRAGMA foreign_keys=ON")
    db.executescript("""
        CREATE TABLE qualification (
            id TEXT PRIMARY KEY, name TEXT, family TEXT, managing_body TEXT,
            status TEXT, grade TEXT, registration_number TEXT
        );
        CREATE TABLE source_dataset (
            id TEXT PRIMARY KEY, title TEXT, provider TEXT,
            source_url TEXT, raw_path TEXT, retrieved_at_kst TEXT,
            source_modified_at TEXT, sha256 TEXT, raw_row_count INTEGER
        );
        CREATE TABLE qualification_acquisition_evidence (
            qualification_id TEXT PRIMARY KEY REFERENCES qualification(id),
            lower_bound_count INTEGER NOT NULL, period_end_year INTEGER NOT NULL,
            source_id TEXT NOT NULL REFERENCES source_dataset(id),
            source_url TEXT NOT NULL, source_sha256 TEXT NOT NULL,
            verdict TEXT NOT NULL, breakdown_json TEXT NOT NULL
        );
        CREATE TABLE private_acquisition_evidence (
            qualification_id TEXT PRIMARY KEY REFERENCES qualification(id),
            period_year INTEGER NOT NULL, annual_reported_count INTEGER NOT NULL,
            verdict TEXT NOT NULL, source_id TEXT NOT NULL REFERENCES source_dataset(id)
        );
    """)
    db.execute("INSERT INTO qualification VALUES (?,?,?,?,?,?,?)",
               (QID, NAME, "private", "사단법인 병원코디네이터협회",
                "등록완료", "단일등급", "2017-005497"))
    create_schema(db)
    db.execute("INSERT INTO source_dataset (id) VALUES ('other')")
    db.execute("INSERT INTO private_acquisition_evidence VALUES (?,?,?,?,?)",
               (QID, 2025, 979, "current_total_unknown", "other"))
    return db


class HcaOnlineRoundTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.evidence = verify_official_sources()
        cls.event = build_event(cls.evidence)

    def test_exact_identity_threshold_and_public_online_dates(self) -> None:
        self.assertEqual(self.evidence["registration_number"], "2017-005497")
        self.assertEqual(self.evidence["pqi_2019_single_grade_acquirers"], 1296)
        self.assertEqual(self.evidence["pqi_2022_single_grade_acquirers"], 1020)
        self.assertEqual(self.event["qualification_id"], QID)
        self.assertEqual(self.event["source_record_url"], APPLICATIONS_URL)
        self.assertEqual(self.event["round_label"], "제132회 온라인")
        self.assertEqual(self.event["registration_start"], "2026-12-01")
        self.assertEqual(self.event["registration_end"], "2026-12-30")
        self.assertEqual(self.event["exam_start"], "2026-12-31")
        self.assertEqual(self.event["exam_location"], "온라인")
        self.assertIsNone(self.event["exam_start_time"])
        self.assertEqual(self.event["phase"], "written")
        self.assertIsNone(self.event["result_date"])
        self.assertNotIn("김포대학교", self.event["exam_title"])
        self.assertNotIn("장안대학교", self.event["exam_title"])

    def test_idempotent_import_preserves_2025_annual_count(self) -> None:
        with closing(memory_catalog()) as db:
            first = import_event(db, self.event)
            second = import_event(db, self.event)
            self.assertEqual((first["before"], first["after"]), (0, 1))
            self.assertEqual((second["before"], second["after"], second["replaced"]), (1, 1, 1))
            self.assertEqual(db.execute(
                "SELECT registration_start,registration_end,exam_start,result_date "
                "FROM exam_event WHERE id=?", (EVENT_ID,)).fetchone(),
                ("2026-12-01", "2026-12-30", "2026-12-31", None))
            self.assertEqual(db.execute(
                "SELECT lower_bound_count,period_end_year,source_id,source_url,verdict "
                "FROM qualification_acquisition_evidence WHERE qualification_id=?", (QID,)).fetchone(),
                (1296, 2019, ACQUISITION_SOURCE_ID, PQI_URL, "over_1000_verified"))
            self.assertEqual(db.execute(
                "SELECT period_year,annual_reported_count FROM private_acquisition_evidence "
                "WHERE qualification_id=?", (QID,)).fetchone(), (2025, 979))
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_duplicate_sitting_rejected(self) -> None:
        with closing(memory_catalog()) as db:
            other = empty_event("other:hca132", "other", 1, NAME, {})
            other.update(qualification_id=QID, exam_start="2026-12-31")
            db.execute(INSERT_EVENT, other)
            with self.assertRaisesRegex(ValueError, "Another source"):
                import_event(db, self.event)
            self.assertEqual(db.execute(
                "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,)).fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
