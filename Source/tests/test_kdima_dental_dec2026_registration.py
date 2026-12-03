"""Only KDIMA's three named December written exams inherit notice 1631."""

from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from enrich_kdima_dental_dec2026 import (
    EXAM_DAY, NOTICE, QUALIFICATION_ID, REGISTRATION, SOURCE_ID, TARGETS,
    enrich, verify_notice,
)


class KdimaDecemberRegistrationTests(unittest.TestCase):
    def test_verified_notice_and_repeatable_exact_update(self) -> None:
        verify_notice()
        with tempfile.TemporaryDirectory() as directory:
            with closing(sqlite3.connect(Path(directory) / "test.sqlite3")) as connection:
                connection.execute(
                    "CREATE TABLE exam_event (id TEXT PRIMARY KEY,source_id TEXT,"
                    "qualification_id TEXT,phase TEXT,round_label TEXT,exam_start TEXT,"
                    "exam_end TEXT,registration_start TEXT,registration_end TEXT,"
                    "source_record_url TEXT,raw_payload_json TEXT)"
                )
                for identifier, label in TARGETS:
                    connection.execute(
                        "INSERT INTO exam_event VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (identifier, SOURCE_ID, QUALIFICATION_ID, "written", label,
                         EXAM_DAY, EXAM_DAY, None, None, None, "{}"),
                    )
                practical = f"{SOURCE_ID}:2027-01-17:2급:practical"
                connection.execute(
                    "INSERT INTO exam_event VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (practical, SOURCE_ID, QUALIFICATION_ID, "practical", "2급",
                     "2027-01-17", "2027-01-17", None, None, None, "{}"),
                )
                self.assertEqual(enrich(connection), 3)
                self.assertEqual(enrich(connection), 3)
                rows = connection.execute(
                    "SELECT registration_start,registration_end,source_record_url,raw_payload_json "
                    "FROM exam_event WHERE phase='written'"
                ).fetchall()
                self.assertEqual(len(rows), 3)
                for start, end, url, raw in rows:
                    self.assertEqual((start, end, url), (*REGISTRATION, NOTICE))
                    self.assertEqual(json.loads(raw)["registration_notice"]["url"], NOTICE)
                self.assertEqual(tuple(connection.execute(
                    "SELECT registration_start,registration_end FROM exam_event WHERE id=?",
                    (practical,),
                ).fetchone()), (None, None))

    def test_rejects_a_changed_round_without_partial_update(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with closing(sqlite3.connect(Path(directory) / "test.sqlite3")) as connection:
                connection.execute(
                    "CREATE TABLE exam_event (id TEXT PRIMARY KEY,source_id TEXT,"
                    "qualification_id TEXT,phase TEXT,round_label TEXT,exam_start TEXT,"
                    "exam_end TEXT,registration_start TEXT,registration_end TEXT,"
                    "source_record_url TEXT,raw_payload_json TEXT)"
                )
                for index, (identifier, label) in enumerate(TARGETS):
                    connection.execute(
                        "INSERT INTO exam_event VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (identifier, SOURCE_ID, QUALIFICATION_ID, "written",
                         "wrong" if index == 1 else label, EXAM_DAY, EXAM_DAY,
                         None, None, None, "{}"),
                    )
                with self.assertRaisesRegex(ValueError, "event changed"):
                    enrich(connection)
                self.assertEqual(connection.execute(
                    "SELECT COUNT(*) FROM exam_event WHERE registration_start IS NOT NULL"
                ).fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
