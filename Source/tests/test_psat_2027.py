from __future__ import annotations

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import build_catalog
import build_exam_events
import import_psat_2027 as psat
from web import search_index


class Psat2027Tests(unittest.TestCase):
    def test_official_dates_and_eligibility(self):
        rows = psat.official_rows()
        self.assertEqual(
            [(row["kind"], row["registration_start"], row["exam_date"],
              row["result_date"]) for row in rows],
            [("심화", "2027-01-18", "2027-02-27", "2027-03-23"),
             ("기본", "2027-05-17", "2027-07-10", "2027-08-03")],
        )

    def test_import_is_searchable_and_idempotent(self):
        with tempfile.TemporaryDirectory() as directory:
            with closing(sqlite3.connect(Path(directory) / "catalog.sqlite3")) as connection:
                build_catalog.create_schema(connection)
                build_exam_events.create_schema(connection)
                connection.execute(
                    "CREATE TABLE qnet_catalog_map (qnet_code TEXT, qualification_id TEXT)"
                )
                for _ in range(2):
                    psat.import_rows(connection, psat.official_rows())
                self.assertEqual(connection.execute(
                    "SELECT COUNT(*) FROM exam_event WHERE qualification_id=?",
                    (psat.QUALIFICATION_ID,),
                ).fetchone()[0], 2)
                self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
                self.assertEqual(
                    search_index.search_ids(connection, "피셋", "public_certification")[0],
                    psat.QUALIFICATION_ID,
                )


if __name__ == "__main__":
    unittest.main()
