"""Independent source and in-memory import checks for 창업지도사 제122회."""

import sqlite3
import unittest
from contextlib import closing

from build_exam_events import INSERT_EVENT, create_schema, empty_event
from import_jidosa_round122_2027_private_high_agent import (
    ACQUISITION_SOURCE_ID, EVENT_ID, PRESS_URL, QID, SOURCE_ID,
    build_event, import_event, verify_official_sources,
)


def memory_catalog() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.execute("PRAGMA foreign_keys=ON")
    connection.executescript("""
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
    connection.execute(
        "INSERT INTO qualification VALUES (?,?,?,?,?,?,?)",
        (QID, "창업지도사", "private", "(사)한국창업지도사협회",
         "등록완료", "1급,2급", "2010-0057"),
    )
    create_schema(connection)
    connection.execute("INSERT INTO source_dataset (id) VALUES ('other')")
    connection.execute(
        "INSERT INTO private_acquisition_evidence VALUES (?,?,?,?,?)",
        (QID, 2025, 589, "current_total_unknown", "other"),
    )
    return connection


class JidosaRound122Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.evidence = verify_official_sources()
        cls.event = build_event(cls.evidence)

    def test_issuer_identity_threshold_and_exam_only_dates(self) -> None:
        self.assertEqual(self.evidence["registration_number"], "2010-0057")
        self.assertEqual(self.evidence["issuer_reported_approximate_cumulative_grade2_holders"], 9000)
        self.assertEqual(self.event["qualification_id"], QID)
        self.assertEqual(self.event["round_label"], "제122회 2급")
        self.assertEqual(self.event["registration_end"], "2027-02-15")
        self.assertEqual(self.event["exam_start"], "2027-02-27")
        self.assertEqual(self.event["exam_start_time"], "10:00")
        self.assertIsNone(self.event["registration_start"])
        self.assertIsNone(self.event["result_date"])
        self.assertIsNone(self.event["exam_location"])
        for key in ("registration_start", "registration_end",
                    "online_registration_start", "online_registration_end",
                    "exam_start", "exam_end", "exam_date_raw"):
            self.assertNotIn("2026-12-28", str(self.event[key]))
            self.assertNotIn("2027-01-06", str(self.event[key]))

    def test_idempotent_import_and_annual_count_preserved(self) -> None:
        with closing(memory_catalog()) as connection:
            first = import_event(connection, self.event)
            second = import_event(connection, self.event)
            self.assertEqual((first["before"], first["after"]), (0, 1))
            self.assertEqual(
                (second["before"], second["after"], second["replaced"]),
                (1, 1, 1),
            )
            self.assertEqual(connection.execute(
                "SELECT registration_end,exam_start,result_date FROM exam_event WHERE id=?",
                (EVENT_ID,),
            ).fetchone(), ("2027-02-15", "2027-02-27", None))
            self.assertEqual(connection.execute(
                "SELECT lower_bound_count,period_end_year,source_id,source_url,verdict "
                "FROM qualification_acquisition_evidence WHERE qualification_id=?", (QID,),
            ).fetchone(), (9000, 2025, ACQUISITION_SOURCE_ID,
                           PRESS_URL, "over_1000_verified"))
            self.assertEqual(connection.execute(
                "SELECT period_year,annual_reported_count,verdict FROM private_acquisition_evidence "
                "WHERE qualification_id=?", (QID,),
            ).fetchone(), (2025, 589, "current_total_unknown"))
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_duplicate_sitting_rejected(self) -> None:
        with closing(memory_catalog()) as connection:
            other = empty_event("other:jidosa", "other", 1, "창업지도사", {})
            other.update(qualification_id=QID, exam_start="2027-02-27")
            connection.execute(INSERT_EVENT, other)
            with self.assertRaisesRegex(ValueError, "Another source"):
                import_event(connection, self.event)
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,),
            ).fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
