from __future__ import annotations

import sqlite3
import unittest
from pathlib import Path

import import_kcoach_coaching_2026_2027 as coaching


ROOT = Path(__file__).resolve().parents[1]


class CoachExam2026_2027Tests(unittest.TestCase):
    def test_official_notices_define_last_2026_and_six_2027_rounds(self):
        rows = coaching.official_rows()
        self.assertEqual(len(rows[2026]), 1)
        self.assertEqual(rows[2026][0]["exam_start"], "2026-12-12")
        self.assertEqual(rows[2026][0]["exam_end"], "2026-12-13")
        self.assertEqual(len(rows[2027]), 12)
        self.assertEqual(rows[2027][0]["exam_start"], "2027-02-01")
        self.assertEqual(rows[2027][1]["exam_start"], "2027-02-20")
        self.assertEqual(rows[2027][-1]["exam_end"], "2027-12-12")
        self.assertEqual([row["phase"] for row in rows[2027][:4]],
                         ["written", "practical", "written", "practical"])

    def test_three_exact_pqi_registrations_have_correct_stages(self):
        with sqlite3.connect(ROOT / "catalog.sqlite3") as connection:
            identities = coaching.catalog_identities(connection)
            rows = connection.execute(
                "SELECT qualification_id, phase, exam_start, exam_title "
                "FROM exam_event WHERE source_id IN (?,?) ORDER BY qualification_id,exam_start,phase",
                (coaching.SOURCES[2026]["id"], coaching.SOURCES[2027]["id"]),
            ).fetchall()
        self.assertEqual(set(identities), {"KAC", "KPC", "KSC"})
        self.assertEqual(len(rows), 39)
        for label, identifier in identities.items():
            relevant = [row for row in rows if row[0] == identifier]
            self.assertEqual(len(relevant), 13)
            self.assertTrue(all(label in row[3] for row in relevant))
            self.assertEqual(relevant[0][2], "2026-12-12")


if __name__ == "__main__":
    unittest.main()
