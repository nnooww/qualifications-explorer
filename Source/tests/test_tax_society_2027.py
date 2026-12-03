"""Official 2027 Korean Tax Accountants Association schedule import checks."""

import sqlite3
import sys
import unittest
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import import_tax_society_2027 as tax
from build_exam_events import create_schema
sys.path.insert(0, str(ROOT / "web"))
import server
from search_index import former_names


def sample_connection() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.executescript("""
        CREATE TABLE source_dataset (
            id TEXT PRIMARY KEY, title TEXT, provider TEXT, source_url TEXT,
            raw_path TEXT, retrieved_at_kst TEXT, source_modified_at TEXT,
            sha256 TEXT, raw_row_count INTEGER
        );
        CREATE TABLE qualification (
            id TEXT PRIMARY KEY, name TEXT, family TEXT, registration_number TEXT,
            managing_body TEXT, status TEXT
        );
    """)
    create_schema(connection)
    for name, spec in tax.SERIES.items():
        registration = spec["registration_number"]
        connection.execute(
            "INSERT INTO qualification VALUES (?,?,?,?,?,?)",
            (f"P:{registration}", name, "private", registration,
             "한국세무사회", "등록완료"),
        )
    return connection


class TaxSociety2027Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest, cls.entries = tax.checked_source()

    def test_official_source_has_three_distinct_six_round_series(self):
        self.assertEqual(len(self.entries), 18)
        for name, spec in tax.SERIES.items():
            rounds = [entry["round"] for entry in self.entries
                      if entry["series"] == name]
            self.assertEqual(rounds, list(range(spec["first_round"],
                                                spec["first_round"] + 6)))
        self.assertEqual(self.entries[0]["registration_start"], "2027-01-01")
        self.assertEqual(self.entries[0]["exam_start"], "2027-01-30")
        self.assertEqual(self.entries[0]["result_date"], "2027-02-25")
        self.assertEqual(self.entries[5]["exam_start"], "2027-12-04")

    def test_changed_official_day_is_rejected_without_guessing(self):
        raw = tax.RAW.read_bytes()
        corrupted = raw.replace(b"01.30(", b"01.31(", 1)
        self.assertNotEqual(raw, corrupted)
        with self.assertRaises(ValueError):
            tax.parse_official_html(corrupted)

    def test_exact_registration_and_issuer_are_required(self):
        with closing(sample_connection()) as connection:
            self.assertEqual(len(tax.validate_targets(connection)), 3)
            connection.execute(
                "UPDATE qualification SET managing_body='다른 시행기관' WHERE id='P:2008-0259'"
            )
            with self.assertRaises(ValueError):
                tax.validate_targets(connection)

    def test_import_is_idempotent_and_preserves_single_exam_stage(self):
        with closing(sample_connection()) as connection:
            targets = tax.validate_targets(connection)
            tax.import_events(connection, self.manifest, self.entries, targets)
            tax.import_events(connection, self.manifest, self.entries, targets)
            count = connection.execute(
                "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (tax.SOURCE_ID,)
            ).fetchone()[0]
            first = connection.execute(
                "SELECT qualification_id, phase, exam_start, exam_end, "
                "registration_start, result_date, source_record_url "
                "FROM exam_event WHERE id=?",
                (f"{tax.SOURCE_ID}:전산세무회계:130",),
            ).fetchone()
            source = connection.execute(
                "SELECT sha256, raw_row_count FROM source_dataset WHERE id=?",
                (tax.SOURCE_ID,),
            ).fetchone()
        self.assertEqual(count, 18)
        self.assertEqual(first["qualification_id"], "P:2008-0259")
        self.assertEqual(first["phase"], "unspecified")
        self.assertEqual(first["exam_start"], first["exam_end"])
        self.assertEqual(first["registration_start"], "2027-01-01")
        self.assertEqual(first["result_date"], "2027-02-25")
        self.assertEqual(first["source_record_url"], tax.SOURCE_URL)
        self.assertEqual(source["sha256"], self.manifest["sha256"])
        self.assertEqual(source["raw_row_count"], 18)

    def test_official_grade_names_search_only_the_matching_registration(self):
        cases = (
            ("전산세무 2급", "P:2008-0259"),
            ("세무회계 1급", "P:2008-0261"),
            ("기업회계 2급", "P:2008-0260"),
        )
        with closing(server.connect()) as connection:
            for query, identifier in cases:
                with self.subTest(query=query):
                    page = server.qualifications(connection, {"q": [query]})
                    self.assertGreaterEqual(page["total"], 1)
                    self.assertEqual(page["items"][0]["id"], identifier)
                    self.assertEqual(page["items"][0]["matched_alias_kind"], "grade")
                    self.assertEqual(page["items"][0]["next_exam_start"], "2027-01-30")
                    self.assertEqual(former_names(connection, identifier), [])
                    if query == "전산세무 2급":
                        self.assertIn("P:2016-002438", [item["id"] for item in page["items"]])


if __name__ == "__main__":
    unittest.main()
