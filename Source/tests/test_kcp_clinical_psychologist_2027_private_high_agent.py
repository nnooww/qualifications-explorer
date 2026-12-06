"""Independent source and in-memory import checks for the 2027 clinical exam."""

import sqlite3
import unittest
from contextlib import closing

from build_exam_events import INSERT_EVENT, create_schema, empty_event
from import_kcp_clinical_psychologist_2027_private_high_agent import (
    ACQUISITION_SOURCE_ID, LICENSE_URL, QID, SOURCE_ID, build_events,
    import_events, verify_official_sources,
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
        (QID, "임상심리전문가", "private", "(사)한국심리학회",
         "등록완료", "단일등급", "2013-1527"),
    )
    create_schema(connection)
    connection.execute("INSERT INTO source_dataset (id) VALUES ('other')")
    connection.execute(
        "INSERT INTO private_acquisition_evidence VALUES (?,?,?,?,?)",
        (QID, 2025, 124, "current_total_unknown", "other"),
    )
    return connection


class ClinicalPsychologistExamTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.evidence = verify_official_sources()
        cls.events = build_events(cls.evidence)

    def test_identity_threshold_and_exact_stage_dates(self) -> None:
        self.assertEqual(self.evidence["registration_number"], "2013-1527")
        self.assertEqual(self.evidence["official_cumulative_unique_holders"], 2081)
        self.assertEqual(self.evidence["pqi_2025_annual_acquirers_separate"], 124)
        self.assertEqual(
            [(event["phase"], event["exam_start"], event["phase_raw"])
             for event in self.events],
            [("written", "2027-01-29", "필기"),
             ("practical_or_oral", "2027-01-30", "면접")],
        )
        for event in self.events:
            self.assertEqual(event["qualification_id"], QID)
            self.assertIsNone(event["registration_start"])
            self.assertIsNone(event["registration_end"])
            self.assertIsNone(event["result_date"])

    def test_import_idempotent_without_shared_catalog(self) -> None:
        with closing(memory_catalog()) as connection:
            first = import_events(connection, self.events)
            second = import_events(connection, self.events)
            self.assertEqual((first["before"], first["after"]), (0, 2))
            self.assertEqual(
                (second["before"], second["after"], second["replaced"]),
                (2, 2, 2),
            )
            self.assertEqual(connection.execute(
                "SELECT phase,exam_start FROM exam_event WHERE source_id=? ORDER BY exam_start",
                (SOURCE_ID,),
            ).fetchall(), [("written", "2027-01-29"),
                           ("practical_or_oral", "2027-01-30")])
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
            cumulative = connection.execute(
                "SELECT lower_bound_count,period_end_year,source_id,source_url,verdict "
                "FROM qualification_acquisition_evidence WHERE qualification_id=?", (QID,),
            ).fetchone()
            self.assertEqual(cumulative, (2081, 2023, ACQUISITION_SOURCE_ID,
                                          LICENSE_URL, "over_1000_verified"))
            annual = connection.execute(
                "SELECT period_year,annual_reported_count,verdict "
                "FROM private_acquisition_evidence WHERE qualification_id=?", (QID,),
            ).fetchone()
            self.assertEqual(annual, (2025, 124, "current_total_unknown"))

    def test_duplicate_sitting_is_rejected(self) -> None:
        with closing(memory_catalog()) as connection:
            other = empty_event("other:clinical", "other", 1, "임상심리전문가", {})
            other.update(qualification_id=QID, exam_start="2027-01-29")
            connection.execute(INSERT_EVENT, other)
            with self.assertRaisesRegex(ValueError, "Another source"):
                import_events(connection, self.events)
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,),
            ).fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
