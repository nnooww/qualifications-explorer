"""Issuer December rounds must not overwrite the 2027 economics calendars."""

import sqlite3
import unittest
from contextlib import closing

from build_exam_events import INSERT_EVENT, create_schema, empty_event
from import_economics_tests_2026_dec import (
    QUALIFICATIONS, SOURCE_MK, SOURCE_TESAT, build_events,
    import_events, validate_sources, verify_catalog,
)


class Economics2026DecemberTests(unittest.TestCase):
    def make_catalog(self):
        connection = sqlite3.connect(":memory:")
        connection.execute("PRAGMA foreign_keys=ON")
        connection.executescript(
            """CREATE TABLE qualification (
                   id TEXT PRIMARY KEY, family TEXT, name TEXT,
                   managing_body TEXT, status TEXT, registration_number TEXT
               );
               CREATE TABLE source_dataset (
                   id TEXT PRIMARY KEY, title TEXT, provider TEXT,
                   source_url TEXT, raw_path TEXT, retrieved_at_kst TEXT,
                   source_modified_at TEXT, sha256 TEXT, raw_row_count INTEGER
               );"""
        )
        for qid, (name, issuer, number) in QUALIFICATIONS.items():
            connection.execute("INSERT INTO qualification VALUES (?,?,?,?,?,?)",
                               (qid, "private", name, issuer, "등록완료", number))
        create_schema(connection)
        for source in ("tesat-general-2027", "maekyung-2027"):
            connection.execute("INSERT INTO source_dataset (id) VALUES (?)", (source,))
        future_tesat = empty_event("tesat-general-2027:111", "tesat-general-2027", 1,
                                   QUALIFICATIONS["P:2009-0008"][0], {})
        future_tesat.update(qualification_id="P:2009-0008", round_label="제111회",
                            exam_start="2027-02-20")
        future_mk = empty_event("maekyung-2027:119", "maekyung-2027", 1,
                                QUALIFICATIONS["P:2009-0342"][0], {})
        future_mk.update(qualification_id="P:2009-0342", round_label="제119회",
                         exam_start="2027-01-09")
        connection.executemany(INSERT_EVENT, [future_tesat, future_mk])
        return connection

    def test_official_threshold_dates_and_repeatable_import(self):
        evidence = validate_sources()
        self.assertGreaterEqual(evidence["tesat_2020"], 1000)
        self.assertGreaterEqual(evidence["mk_adult_2025"], 1000)
        self.assertGreaterEqual(evidence["mk_teen_2024"] + evidence["mk_teen_2025"], 1000)
        grouped = build_events()
        self.assertEqual((len(grouped[SOURCE_TESAT]), len(grouped[SOURCE_MK])), (1, 2))
        dates = [(e["qualification_id"], e["round_label"], e["exam_start"], e["result_date"])
                 for events in grouped.values() for e in events]
        self.assertEqual(dates, [
            ("P:2009-0008", "제110회", "2026-12-19", "2026-12-24"),
            ("P:2009-0342", "제118회", "2026-12-05", "2026-12-11"),
            ("P:2012-0277", "제55회", "2026-12-05", "2026-12-11"),
        ])
        with closing(self.make_catalog()) as connection:
            prior = connection.execute(
                "SELECT id,source_id,exam_start FROM exam_event WHERE exam_start>='2027-01-01' ORDER BY id"
            ).fetchall()
            first = import_events(connection, grouped)
            second = import_events(connection, grouped)
            self.assertEqual((first["events_before"], first["events_after"]), (2, 5))
            self.assertEqual((second["events_before"], second["events_after"]), (5, 5))
            self.assertEqual(second["replaced_source_events"], 3)
            self.assertEqual(connection.execute(
                "SELECT id,source_id,exam_start FROM exam_event WHERE exam_start>='2027-01-01' ORDER BY id"
            ).fetchall(), prior)
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_duplicate_from_another_source_is_rejected(self):
        grouped = build_events()
        with closing(self.make_catalog()) as connection:
            original = grouped[SOURCE_MK][0]
            duplicate = empty_event("other:118", "maekyung-2027", 2,
                                    QUALIFICATIONS["P:2009-0342"][0], {})
            duplicate.update(qualification_id=original["qualification_id"],
                             round_label=original["round_label"],
                             exam_start=original["exam_start"])
            connection.execute(INSERT_EVENT, duplicate)
            with self.assertRaisesRegex(ValueError, "already recorded"):
                verify_catalog(connection, grouped)


if __name__ == "__main__":
    unittest.main()
