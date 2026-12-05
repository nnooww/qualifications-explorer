"""KPC ERP and SMAT December result dates have source and identity checks."""

import sqlite3
import unittest
from contextlib import closing

from build_exam_events import INSERT_EVENT, create_schema, empty_event
from import_kpc_2026_yearend_results import (
    QUALIFICATIONS, SOURCE_ID, build_events, import_events, verify_catalog,
)


class Kpc2026YearendResultsTests(unittest.TestCase):
    def make_catalog(self):
        connection = sqlite3.connect(":memory:")
        connection.execute("PRAGMA foreign_keys=ON")
        connection.executescript(
            """CREATE TABLE qualification (
                   id TEXT PRIMARY KEY, family TEXT, name TEXT,
                   managing_body TEXT, status TEXT, registration_number TEXT,
                   accredited TEXT
               );
               CREATE TABLE source_dataset (
                   id TEXT PRIMARY KEY, title TEXT, provider TEXT,
                   source_url TEXT, raw_path TEXT, retrieved_at_kst TEXT,
                   source_modified_at TEXT, sha256 TEXT, raw_row_count INTEGER
               );"""
        )
        for qid, (name, _slug, _pqi_id, _grades) in QUALIFICATIONS.items():
            connection.execute(
                "INSERT INTO qualification VALUES (?,?,?,?,?,?,?)",
                (qid, "private", name, "한국생산성본부", "등록완료", qid[2:], "공인"),
            )
        for source in ("kpc-private-2026-december-live", "kpc-private-2027-pdf"):
            connection.execute("INSERT INTO source_dataset (id) VALUES (?)", (source,))
        create_schema(connection)
        future = empty_event("kpc-private-2027-pdf:ERP", "kpc-private-2027-pdf", 1,
                             "ERP회계정보관리사", {})
        future.update(qualification_id="P:2008-0193", round_label="제1회",
                      exam_start="2027-01-23")
        connection.execute(INSERT_EVENT, future)
        december = empty_event("kpc-private-2026-december-live:SMAT",
                               "kpc-private-2026-december-live", 1,
                               "SMAT(서비스경영자격)", {})
        december.update(qualification_id="P:2013-0384", round_label="제8회",
                        exam_start="2026-12-12", result_date="2026-12-31")
        connection.execute(INSERT_EVENT, december)
        return connection

    def test_verified_dates_threshold_and_idempotence(self):
        events, evidence = build_events()
        self.assertEqual(len(events), 5)
        self.assertEqual({e["qualification_id"] for e in events}, set(QUALIFICATIONS))
        self.assertEqual({e["exam_start"] for e in events}, {"2026-11-28"})
        self.assertEqual({e["result_date"] for e in events},
                         {"2026-12-15", "2026-12-18"})
        for item in evidence.values():
            self.assertTrue(all(grade["acquisitions_in_one_year"] > 1000
                                for grade in item["grades"].values()))
        smat = next(event for event in events if event["qualification_id"] == "P:2013-0384")
        self.assertEqual((smat["round_label"], smat["result_date"]),
                         ("제7회", "2026-12-18"))
        with closing(self.make_catalog()) as connection:
            preserved = connection.execute(
                "SELECT id,exam_start,result_date FROM exam_event WHERE source_id<>? ORDER BY id",
                (SOURCE_ID,),
            ).fetchall()
            first = import_events(connection, events)
            second = import_events(connection, events)
            self.assertEqual((first["events_before"], first["events_after"]), (2, 7))
            self.assertEqual((second["events_before"], second["events_after"]), (7, 7))
            self.assertEqual(second["replaced_source_events"], 5)
            self.assertEqual(connection.execute(
                "SELECT id,exam_start,result_date FROM exam_event WHERE source_id<>? ORDER BY id",
                (SOURCE_ID,),
            ).fetchall(), preserved)
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_duplicate_from_another_source_rejected(self):
        events, _ = build_events()
        with closing(self.make_catalog()) as connection:
            duplicate = empty_event("kpc-private-2027-pdf:ERP-dup",
                                    "kpc-private-2027-pdf", 3,
                                    "ERP회계정보관리사", {})
            duplicate.update(qualification_id="P:2008-0193", round_label="제6회",
                             exam_start="2026-11-28")
            connection.execute(INSERT_EVENT, duplicate)
            with self.assertRaisesRegex(ValueError, "already recorded"):
                verify_catalog(connection, events)


if __name__ == "__main__":
    unittest.main()
