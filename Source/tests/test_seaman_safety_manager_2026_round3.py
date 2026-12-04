"""Check official ship safety manager dates and an isolated, repeatable import."""

import sqlite3
import unittest

from build_exam_events import INSERT_EVENT, create_schema, empty_event
from import_seaman_safety_manager_2026_round3 import (
    QUALIFICATION_ID, SOURCE_ID, STAGES, import_events, validate_notice,
)


class ShipSafetyManagerRoundThreeTests(unittest.TestCase):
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
            "INSERT INTO qualification (id, family, name, managing_body) VALUES (?, ?, ?, ?)",
            [
                (QUALIFICATION_ID, "national_professional", "선박안전관리사", "한국해양수산연수원"),
                ("NP:다른자격", "national_professional", "다른자격", "다른 기관"),
            ],
        )
        create_schema(connection)
        connection.execute("INSERT INTO source_dataset (id) VALUES ('unrelated')")
        unrelated = empty_event("unrelated:1", "unrelated", 1, "다른자격", {})
        unrelated.update(qualification_id="NP:다른자격", exam_start="2026-12-31")
        connection.execute(INSERT_EVENT, unrelated)
        return connection

    def test_pdf_dates_roles_and_idempotent_import(self):
        validate_notice()
        with self.make_catalog() as connection:
            unrelated = connection.execute("SELECT * FROM exam_event WHERE id='unrelated:1'").fetchone()
            self.assertEqual(import_events(connection)["events_after"], 3)
            rows = connection.execute(
                """SELECT phase, phase_raw, round_label, registration_start,
                          registration_end, exam_start, exam_start_time,
                          result_date, source_record_url
                   FROM exam_event WHERE source_id=? ORDER BY source_row""",
                (SOURCE_ID,),
            ).fetchall()
            self.assertEqual(len(rows), 2)
            self.assertEqual(
                [(row[0], row[3], row[4], row[5], row[6], row[7]) for row in rows],
                [(stage["phase"], "2026-11-02", "2026-11-03",
                  stage["exam_date"], "10:00", stage["result_date"]) for stage in STAGES],
            )
            self.assertIn("2급, 3급", rows[0][2])
            self.assertIn("2급", rows[1][2])
            self.assertNotIn("3급", rows[1][2])
            self.assertTrue(all("lems.seaman.or.kr" in row[8] for row in rows))
            second = import_events(connection)
            self.assertEqual((second["events_before"], second["events_after"]), (3, 3))
            self.assertEqual(second["replaced_source_events"], 2)
            self.assertEqual(
                connection.execute("SELECT * FROM exam_event WHERE id='unrelated:1'").fetchone(),
                unrelated,
            )
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_duplicate_from_other_source_is_rejected(self):
        with self.make_catalog() as connection:
            duplicate = empty_event("unrelated:2", "unrelated", 2, "선박안전관리사", {})
            duplicate.update(
                qualification_id=QUALIFICATION_ID,
                exam_start="2026-12-05",
                phase="written",
            )
            connection.execute(INSERT_EVENT, duplicate)
            with self.assertRaisesRegex(ValueError, "already recorded"):
                import_events(connection)
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,)).fetchone()[0],
                0,
            )


if __name__ == "__main__":
    unittest.main()
