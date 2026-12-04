"""Checks for the archived KAIM round-four notice and its catalog import."""

import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import import_kaim_hanja_2026_round4 as importer


class KaimHanjaRoundFourTest(unittest.TestCase):
    def test_official_dates_and_qualification_evidence(self):
        event = importer.build_event()
        self.assertEqual(event["qualification_id"], "P:2008-0280")
        self.assertEqual(event["registration_start"], "2026-10-19")
        self.assertEqual(event["registration_end"], "2026-10-21")
        self.assertEqual(event["exam_start"], "2026-11-21")
        self.assertEqual(event["result_date"], "2026-12-11")
        with closing(sqlite3.connect(importer.DATABASE)) as connection:
            importer.verify_catalog(connection)

    def test_import_replaces_only_its_own_event(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "catalog.sqlite3"
            shutil.copy2(importer.DATABASE, database)
            event = importer.build_event()
            with closing(sqlite3.connect(database)) as connection:
                connection.execute("PRAGMA foreign_keys=ON")
                existing = connection.execute(
                    "SELECT COUNT(*) FROM exam_event WHERE source_id=?",
                    (importer.SOURCE_ID,),
                ).fetchone()[0]
                before, after = importer.import_event(connection, event)
                self.assertEqual(after, before - existing + 1)
                second_before, second_after = importer.import_event(connection, event)
                self.assertEqual(second_before, second_after)
                rows = connection.execute(
                    "SELECT exam_start,result_date FROM exam_event WHERE source_id=?",
                    (importer.SOURCE_ID,),
                ).fetchall()
                self.assertEqual(rows, [("2026-11-21", "2026-12-11")])


if __name__ == "__main__":
    unittest.main()
