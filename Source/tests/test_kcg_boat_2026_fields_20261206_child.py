"""Check official KCG text, exact subtype mapping, and isolated updates."""

import json
import sqlite3
import unittest

from import_kcg_boat_2026_fields_20261206_child import (
    DB, QID, SOURCE_ID, apply, candidates, source_evidence,
)


class KcgBoat2026FieldsTest(unittest.TestCase):
    def test_live_official_sources_and_demand(self):
        evidence = source_evidence()
        self.assertIn("21,241명", evidence["acquisition_evidence"])
        self.assertIn("시험 당일 30분", evidence["registration_end_rule"])
        self.assertIn("종이 필기시험 종료 즉시", evidence["paper_written_result_rule"])
        self.assertIn("60일 전인지 달력상 두 달 전인지 확인되지 않아", evidence["registration_start_note"])

    def test_only_verified_fields_on_exact_2026_events(self):
        with sqlite3.connect(f"file:{DB}?mode=ro", uri=True) as saved:
            rows = candidates(saved)
        self.assertEqual(len(rows), 38)
        staged = sqlite3.connect(":memory:")
        staged.execute(
            "CREATE TABLE exam_event(id TEXT PRIMARY KEY,qualification_id TEXT,source_id TEXT,"
            "exam_start TEXT,registration_start TEXT,registration_end TEXT,result_date TEXT,"
            "raw_payload_json TEXT,online_registration_raw TEXT,online_registration_end TEXT)"
        )
        staged.executemany(
            "INSERT INTO exam_event(id,qualification_id,source_id,exam_start,registration_start,"
            "registration_end,result_date,raw_payload_json) VALUES (?,?,?,?,?,?,?,?)",
            [(r["id"], QID, SOURCE_ID, r["exam_start"], r["registration_start"],
              r["registration_end"], r["result_date"], r["raw_payload_json"])
             for r in rows],
        )
        apply(staged, rows)
        updated = {r[0]: r for r in staged.execute(
            "SELECT id,exam_start,registration_start,registration_end,result_date,"
            "online_registration_end,raw_payload_json FROM exam_event"
        )}
        self.assertEqual(len(updated), 38)
        for original in rows:
            actual = updated[original["id"]]
            self.assertEqual(actual[2], None, "Ambiguous two-month start must stay blank")
            self.assertEqual(actual[3], original["exam_start"])
            self.assertEqual(actual[5], original["exam_start"])
            expected_result = original["exam_start"] if original["phase"] == "written" else None
            self.assertEqual(actual[4], expected_result)
            payload = json.loads(actual[6])
            self.assertIn("registration_start_uncertainty", payload)
        self.assertEqual(sum(row["phase"] == "written" for row in rows), 2)


if __name__ == "__main__":
    unittest.main()
