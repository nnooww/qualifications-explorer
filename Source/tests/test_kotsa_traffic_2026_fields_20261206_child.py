"""Verify the TS source and the 15 isolated field updates."""

import json
import sqlite3
import unittest

from import_kotsa_traffic_2026_fields_20261206_child import (
    DB,
    SOURCE_ID,
    QID,
    apply,
    candidates,
    official_evidence,
)


class TrafficSafety2026Test(unittest.TestCase):
    def test_official_sources_and_usage_threshold(self):
        evidence = official_evidence()
        self.assertGreater(evidence["issuance_2002_2025_total"], 1000)
        self.assertEqual(evidence["issuance_2002_2025_total"], 56430)
        self.assertEqual(evidence["rail_2025_after_exam_issuances"], 4014)
        self.assertIn("does not identify unique people", evidence["issuance_interpretation"])
        self.assertIn("시험 종료 직후", evidence["result_rule"])

    def test_isolated_events_receive_only_verified_dates(self):
        with sqlite3.connect(f"file:{DB}?mode=ro", uri=True) as saved:
            rows = candidates(saved)
        self.assertEqual(len(rows), 15)
        staged = sqlite3.connect(":memory:")
        staged.execute(
            "CREATE TABLE exam_event(id TEXT PRIMARY KEY,qualification_id TEXT,source_id TEXT,"
            "exam_start TEXT,registration_start TEXT,registration_end TEXT,result_date TEXT,"
            "raw_payload_json TEXT,online_registration_raw TEXT,online_registration_start TEXT,"
            "online_registration_end TEXT,in_person_registration_raw TEXT,"
            "in_person_registration_start TEXT)"
        )
        staged.executemany(
            "INSERT INTO exam_event(id,qualification_id,source_id,exam_start,"
            "registration_start,registration_end,result_date,raw_payload_json) "
            "VALUES (?,?,?,?,?,?,?,?)",
            [(r["id"], QID, SOURCE_ID, r["exam_start"], r["registration_start"],
              r["registration_end"], r["result_date"], r["raw_payload_json"])
             for r in rows],
        )
        apply(staged, rows, official_evidence())
        for row in staged.execute(
            "SELECT exam_start,registration_start,registration_end,result_date,"
            "in_person_registration_raw,raw_payload_json FROM exam_event"
        ):
            self.assertEqual(row[1], "2026-09-21")
            self.assertEqual(row[3], row[0])
            self.assertIn("빈 좌석", row[4])
            self.assertIn("Seat-dependent", json.loads(row[5])["in_person_last_day_rule"])
        self.assertEqual(staged.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0], 15)


if __name__ == "__main__":
    unittest.main()
