"""Check official Court evidence and isolated repeatable law-scrivener import."""

import sqlite3
import unittest
from contextlib import closing

from build_exam_events import INSERT_EVENT, create_schema, empty_event
from import_scourt_law_scrivener_2026_result import (
    BODY,
    NAME,
    QID,
    SOURCE_ID,
    build_events,
    checked_bytes,
    import_events,
    validate_sources,
)


class CourtLawScrivenerResultTests(unittest.TestCase):
    def make_catalog(self):
        connection = sqlite3.connect(":memory:")
        connection.execute("PRAGMA foreign_keys=ON")
        connection.executescript(
            """CREATE TABLE qualification (
                   id TEXT PRIMARY KEY, family TEXT, name TEXT, managing_body TEXT
               );
               CREATE TABLE source_dataset (
                   id TEXT PRIMARY KEY, title TEXT, provider TEXT,
                   source_url TEXT, raw_path TEXT, retrieved_at_kst TEXT,
                   source_modified_at TEXT, sha256 TEXT, raw_row_count INTEGER
               );"""
        )
        connection.executemany(
            "INSERT INTO qualification (id,family,name,managing_body) VALUES (?,?,?,?)",
            [(QID, "national_professional", NAME, BODY),
             ("NP:무관한자격", "national_professional", "무관한자격", "다른 기관")],
        )
        create_schema(connection)
        connection.execute("INSERT INTO source_dataset (id) VALUES ('unrelated')")
        unrelated = empty_event("unrelated:1", "unrelated", 1, "무관한자격", {})
        unrelated.update(qualification_id="NP:무관한자격", exam_start="2027-05-01")
        connection.execute(INSERT_EVENT, unrelated)
        return connection

    def test_dates_and_idempotent_import(self):
        evidence = validate_sources()
        self.assertEqual(evidence["official_notice"], "법원행정처 공고 제2026-220호")
        event, = build_events()
        self.assertEqual(event["qualification_id"], QID)
        self.assertEqual(event["phase"], "written")
        self.assertEqual((event["registration_start"], event["registration_end"]),
                         ("2026-09-23", "2026-10-01"))
        self.assertEqual((event["exam_start"], event["exam_end"]),
                         ("2026-10-30", "2026-10-31"))
        self.assertEqual(event["result_date"], "2027-02-03")
        self.assertLess(event["exam_end"], "2026-12-05")
        self.assertGreater(event["result_date"], "2026-12-05")
        self.assertIn("exam.scourt.go.kr", event["source_record_url"])

        with closing(self.make_catalog()) as connection:
            unrelated_before = connection.execute(
                "SELECT * FROM exam_event WHERE id='unrelated:1'"
            ).fetchone()
            first = import_events(connection, [event])
            second = import_events(connection, [event])
            self.assertEqual((first["events_before"], first["events_after"]), (1, 2))
            self.assertEqual((second["events_before"], second["events_after"]), (2, 2))
            self.assertEqual(second["replaced_source_events"], 1)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM exam_event WHERE source_id=?",
                                                (SOURCE_ID,)).fetchone()[0], 1)
            self.assertEqual(connection.execute("SELECT * FROM exam_event WHERE id='unrelated:1'").fetchone(),
                             unrelated_before)
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_other_source_duplicate_is_rejected(self):
        event, = build_events()
        with closing(self.make_catalog()) as connection:
            duplicate = empty_event("unrelated:2", "unrelated", 2, NAME, {})
            duplicate.update(
                qualification_id=QID,
                exam_start=event["exam_start"],
                exam_end=event["exam_end"],
                round_label=event["round_label"],
            )
            connection.execute(INSERT_EVENT, duplicate)
            with self.assertRaisesRegex(ValueError, "already recorded"):
                import_events(connection, [event])
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0], 2)

    def test_corrupt_archive_hash_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "SHA-256 changed"):
            checked_bytes(("raw/scourt_law_scrivener_2026_32_second.html", "0" * 64))


if __name__ == "__main__":
    unittest.main()
