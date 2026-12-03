from __future__ import annotations

import sqlite3
import unittest
from pathlib import Path

import import_abacus_2026_final as abacus


ROOT = Path(__file__).resolve().parents[1]


class Abacus2026FinalTests(unittest.TestCase):
    def test_official_final_round_and_exact_pqi_identity(self):
        row = abacus.official_row()
        self.assertEqual(row["exam_date"], "2026-12-20")
        self.assertEqual(row["result_date"], "2027-01-08")
        with sqlite3.connect(ROOT / "catalog.sqlite3") as connection:
            identity = abacus.catalog_identity(connection)
            saved = connection.execute(
                "SELECT qualification_id,registration_start,registration_end,exam_start,result_date "
                "FROM exam_event WHERE source_id=?", (abacus.SOURCE_ID,),
            ).fetchall()
        self.assertEqual(identity["id"], abacus.QUALIFICATION_ID)
        self.assertEqual([tuple(row) for row in saved],
                         [(abacus.QUALIFICATION_ID, "2026-12-07", "2026-12-18",
                           "2026-12-20", "2027-01-08")])


if __name__ == "__main__":
    unittest.main()
