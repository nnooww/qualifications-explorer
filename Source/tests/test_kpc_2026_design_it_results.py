"""Verify KPC IT and design 2026 result rounds are independent of existing rows."""

import sqlite3
import unittest
from contextlib import closing

from build_exam_events import INSERT_EVENT, create_schema, empty_event
from import_kpc_2026_design_it_results import (
    SPECS, SOURCE_ID, build_events, import_events, verify_catalog,
)


class Kpc2026DesignItResultsTests(unittest.TestCase):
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
        for qid, spec in SPECS.items():
            connection.execute(
                "INSERT INTO qualification VALUES (?,?,?,?,?,?,?)",
                (qid, "private", spec["name"], "한국생산성본부", "등록완료",
                 qid[2:], spec["accredited"]),
            )
        for source in ("kpc-private-2026-december-live", "kpc-private-2027-pdf"):
            connection.execute("INSERT INTO source_dataset (id) VALUES (?)", (source,))
        create_schema(connection)
        future = empty_event("kpc-private-2027-pdf:ITQ", "kpc-private-2027-pdf", 1,
                             "정보기술자격(ITQ)", {})
        future.update(qualification_id="P:2008-0191", round_label="제1회",
                      exam_start="2027-01-09")
        connection.execute(INSERT_EVENT, future)
        december = empty_event("kpc-private-2026-december-live:ITQ",
                               "kpc-private-2026-december-live", 1,
                               "정보기술자격(ITQ)", {})
        december.update(qualification_id="P:2008-0191", round_label="제12회",
                        exam_start="2026-12-12", result_date="2026-12-31")
        connection.execute(INSERT_EVENT, december)
        return connection

    def test_official_dates_threshold_and_idempotence(self):
        events, evidence = build_events()
        self.assertEqual(len(events), 4)
        self.assertEqual({event["qualification_id"] for event in events}, set(SPECS))
        self.assertTrue(all(item["acquisitions_in_one_year"] > 1000
                            for item in evidence.values()))
        by_id = {event["qualification_id"]: event for event in events}
        self.assertEqual((by_id["P:2008-0191"]["round_label"],
                          by_id["P:2008-0191"]["exam_start"],
                          by_id["P:2008-0191"]["result_date"]),
                         ("제16회 특별", "2026-11-29", "2026-12-18"))
        self.assertEqual({event["result_date"] for event in events},
                         {"2026-12-18", "2026-12-28"})
        with closing(self.make_catalog()) as connection:
            preserved = connection.execute(
                "SELECT id,exam_start,result_date FROM exam_event WHERE source_id<>? ORDER BY id",
                (SOURCE_ID,),
            ).fetchall()
            first = import_events(connection, events)
            second = import_events(connection, events)
            self.assertEqual((first["events_before"], first["events_after"]), (2, 6))
            self.assertEqual((second["events_before"], second["events_after"]), (6, 6))
            self.assertEqual(second["replaced_source_events"], 4)
            self.assertEqual(connection.execute(
                "SELECT id,exam_start,result_date FROM exam_event WHERE source_id<>? ORDER BY id",
                (SOURCE_ID,),
            ).fetchall(), preserved)

    def test_other_source_duplicate_is_rejected(self):
        events, _ = build_events()
        with closing(self.make_catalog()) as connection:
            duplicate = empty_event("kpc-private-2027-pdf:GTQ-duplicate",
                                    "kpc-private-2027-pdf", 3,
                                    "GTQ(그래픽기술자격)", {})
            duplicate.update(qualification_id="P:2008-0192", round_label="제11회",
                             exam_start="2026-11-28")
            connection.execute(INSERT_EVENT, duplicate)
            with self.assertRaisesRegex(ValueError, "already recorded"):
                verify_catalog(connection, events)


if __name__ == "__main__":
    unittest.main()
