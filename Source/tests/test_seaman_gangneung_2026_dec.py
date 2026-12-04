"""Verify the amended Gangneung notice and its isolated, idempotent import."""

import sqlite3
import unittest

from build_exam_events import INSERT_EVENT, create_schema, empty_event
from import_seaman_gangneung_2026_dec import EXAMS, SOURCE_ID, import_events, validate_notice


class SeamanGangneungDecemberTests(unittest.TestCase):
    def make_catalog(self):
        connection = sqlite3.connect(":memory:")
        connection.execute("PRAGMA foreign_keys=ON")
        connection.executescript(
            """CREATE TABLE qualification (id TEXT PRIMARY KEY, family TEXT, name TEXT);
            CREATE TABLE source_dataset (
                id TEXT PRIMARY KEY, title TEXT, provider TEXT,
                source_url TEXT, raw_path TEXT, retrieved_at_kst TEXT,
                source_modified_at TEXT, sha256 TEXT, raw_row_count INTEGER
            );"""
        )
        connection.executemany(
            "INSERT INTO qualification (id, family, name) VALUES (?, ?, ?)",
            [(spec["qualification_id"], "national_professional", spec["name"])
             for spec in EXAMS] + [("NP:다른자격", "national_professional", "다른자격")],
        )
        create_schema(connection)
        connection.execute("INSERT INTO source_dataset (id) VALUES ('unrelated')")
        unrelated = empty_event("unrelated:1", "unrelated", 1, "다른자격", {})
        unrelated.update(qualification_id="NP:다른자격", exam_start="2026-12-31")
        connection.execute(INSERT_EVENT, unrelated)
        return connection

    def test_pdf_dates_and_idempotent_import(self):
        self.assertEqual(validate_notice(), EXAMS)
        with self.make_catalog() as connection:
            original = connection.execute(
                "SELECT * FROM exam_event WHERE id='unrelated:1'"
            ).fetchone()
            first = import_events(connection)
            self.assertEqual((first["events_before"], first["events_after"]), (1, 4))
            rows = connection.execute(
                """SELECT qualification_id, registration_start, registration_end,
                          exam_start, result_date, phase, source_record_url
                   FROM exam_event WHERE source_id=? ORDER BY source_row""",
                (SOURCE_ID,),
            ).fetchall()
            self.assertEqual(
                [(row[0], row[1], row[2], row[3], row[4], row[5]) for row in rows],
                [(spec["qualification_id"], "2026-12-01", "2026-12-03",
                  spec["exam_date"], spec["exam_date"], "written") for spec in EXAMS],
            )
            self.assertTrue(all("lems.seaman.or.kr" in row[6] for row in rows))
            second = import_events(connection)
            self.assertEqual((second["events_before"], second["events_after"]), (4, 4))
            self.assertEqual(second["replaced_source_events"], 3)
            self.assertEqual(connection.execute(
                "SELECT * FROM exam_event WHERE id='unrelated:1'"
            ).fetchone(), original)
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_duplicate_from_other_source_is_rejected(self):
        with self.make_catalog() as connection:
            duplicate = empty_event("unrelated:2", "unrelated", 2, EXAMS[0]["name"], {})
            duplicate.update(
                qualification_id=EXAMS[0]["qualification_id"],
                exam_start=EXAMS[0]["exam_date"],
            )
            connection.execute(INSERT_EVENT, duplicate)
            with self.assertRaisesRegex(ValueError, "already recorded"):
                import_events(connection)
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,)
            ).fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
