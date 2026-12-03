from __future__ import annotations

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import build_catalog
import build_exam_events
import import_topik_2027 as topik
from web import search_index


class Topik2027Tests(unittest.TestCase):
    def test_notice_uses_korean_dates_and_2026_registration(self):
        rows = topik.official_rows()
        self.assertEqual(len(rows), 15)
        self.assertEqual(
            [(row["mode"], row["round"], row["exam_date"])
             for row in rows if row["round"] in {110, 17, 13}],
            [("PBT", 110, "2027-01-10"),
             ("IBT", 17, "2027-02-20"),
             ("말하기", 13, "2027-03-20")],
        )
        self.assertEqual(rows[0]["registration_start"], "2026-12-08")
        self.assertEqual(rows[6]["registration_start"], "2026-12-15")
        self.assertEqual(rows[1]["exam_date"], "2027-04-11")
        self.assertEqual(rows[-1]["exam_date"], "2027-10-23")
        self.assertTrue(all(row["scope"] == "대한민국" for row in rows))

    def test_import_idempotence_and_search_alias(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "catalog.sqlite3"
            with closing(sqlite3.connect(database)) as connection:
                build_catalog.create_schema(connection)
                build_exam_events.create_schema(connection)
                connection.execute(
                    "CREATE TABLE qnet_catalog_map "
                    "(qnet_code TEXT, qualification_id TEXT)"
                )
                rows = topik.official_rows()
                topik.import_rows(connection, rows)
                topik.import_rows(connection, rows)
                self.assertEqual(
                    connection.execute(
                        "SELECT family,name FROM qualification WHERE id=?",
                        (topik.QUALIFICATION_ID,),
                    ).fetchone(),
                    (topik.FAMILY, topik.QUALIFICATION_NAME),
                )
                self.assertEqual(
                    connection.execute(
                        "SELECT COUNT(*) FROM exam_event WHERE qualification_id=?",
                        (topik.QUALIFICATION_ID,),
                    ).fetchone()[0],
                    len(rows),
                )
                self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
                self.assertEqual(
                    search_index.search_ids(connection, "토픽", topik.FAMILY)[0],
                    topik.QUALIFICATION_ID,
                )


if __name__ == "__main__":
    unittest.main()
