from __future__ import annotations

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import build_catalog
import build_exam_events
import import_history_exam_2027 as history
from web import search_index


class HistoryExam2027Tests(unittest.TestCase):
    def test_official_five_rounds_and_corrected_registration(self):
        rows = history.official_rows()
        self.assertEqual([row["round"] for row in rows], [82, 83, 84, 85, 86])
        self.assertEqual(
            [row["exam_date"] for row in rows],
            ["2027-02-13", "2027-05-23", "2027-08-07",
             "2027-10-16", "2027-11-27"],
        )
        self.assertEqual(rows[0]["registration_start"], "2027-01-12")
        self.assertEqual((rows[3]["registration_start"], rows[3]["registration_end"]),
                         ("2027-09-06", "2027-09-13"))
        self.assertEqual((rows[4]["registration_start"], rows[4]["registration_end"]),
                         ("2027-11-02", "2027-11-09"))
        self.assertTrue(all(not row["registration_weekday_conflict"] for row in rows))

    def test_legacy_family_migration_keeps_foreign_keys_and_indexes(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "old.sqlite3"
            with closing(sqlite3.connect(db)) as connection:
                connection.executescript("""
                    PRAGMA foreign_keys=ON;
                    CREATE TABLE source_dataset(id TEXT PRIMARY KEY);
                    CREATE TABLE qualification (
                        id TEXT PRIMARY KEY,
                        family TEXT NOT NULL CHECK (family IN
                            ('private', 'national_professional', 'national_technical')),
                        name TEXT NOT NULL,
                        source_id TEXT REFERENCES source_dataset(id)
                    );
                    CREATE INDEX qualification_name_idx ON qualification(name);
                    CREATE TABLE exam_event (
                        id TEXT PRIMARY KEY,
                        qualification_id TEXT REFERENCES qualification(id)
                    );
                    INSERT INTO source_dataset VALUES ('original');
                    INSERT INTO qualification VALUES ('original','national_technical','original','original');
                    INSERT INTO exam_event VALUES ('event','original');
                """)
                self.assertTrue(history.ensure_public_family_schema(connection))
                self.assertFalse(history.ensure_public_family_schema(connection))
                self.assertEqual(
                    connection.execute("SELECT id FROM exam_event").fetchall(),
                    [("event",)],
                )
                self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
                self.assertIn(
                    "qualification_name_idx",
                    [row[0] for row in connection.execute(
                        "SELECT name FROM sqlite_master WHERE type='index'"
                    )],
                )
                connection.execute(
                    "INSERT INTO qualification VALUES (?,?,?,?)",
                    ("public", history.FAMILY, "public", "original"),
                )

    def test_import_is_idempotent_and_alias_finds_public_exam(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "catalog.sqlite3"
            with closing(sqlite3.connect(db)) as connection:
                build_catalog.create_schema(connection)
                build_exam_events.create_schema(connection)
                connection.execute(
                    "CREATE TABLE qnet_catalog_map "
                    "(qnet_code TEXT, qualification_id TEXT)"
                )
                rows = history.official_rows()
                self.assertFalse(history.import_rows(connection, rows))
                self.assertFalse(history.import_rows(connection, rows))
                self.assertEqual(
                    connection.execute(
                        "SELECT family,name FROM qualification WHERE id=?",
                        (history.QUALIFICATION_ID,),
                    ).fetchone(),
                    (history.FAMILY, history.QUALIFICATION_NAME),
                )
                self.assertEqual(
                    connection.execute(
                        "SELECT exam_start FROM exam_event WHERE qualification_id=? "
                        "ORDER BY exam_start", (history.QUALIFICATION_ID,),
                    ).fetchall(),
                    [(row["exam_date"],) for row in rows],
                )
                self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
                self.assertEqual(
                    search_index.search_ids(connection, "한능검", history.FAMILY)[0],
                    history.QUALIFICATION_ID,
                )


if __name__ == "__main__":
    unittest.main()
