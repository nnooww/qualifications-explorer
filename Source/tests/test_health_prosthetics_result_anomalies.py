"""Focused checks for historical prosthetist result-date corrections."""

import json
import sqlite3
import unittest
from pathlib import Path

from bs4 import BeautifulSoup

import correct_health_prosthetics_result_anomalies as fix


def fake_database() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("""CREATE TABLE exam_event (
        id TEXT PRIMARY KEY, source_id TEXT, source_row INTEGER, source_record_id TEXT,
        qualification_name TEXT, round_label TEXT, phase TEXT,
        exam_start TEXT, result_date TEXT, result_date_end TEXT,
        raw_payload_json TEXT, exam_title TEXT
    )""")
    raw = fix.source_rows()
    for event_id, line, _, round_label, name, phase, exam, source_result, _ in fix.ROWS:
        conn.execute("INSERT INTO exam_event VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", (
            event_id, "15061941", line, f"{raw[line]['연도']}:{round_label}:{name}", name, round_label, phase,
            exam, source_result, None, json.dumps(raw[line], ensure_ascii=False),
            raw[line]["시험명"],
        ))
    conn.execute("INSERT INTO exam_event VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", (
        "unrelated", "15061941", 0, "0:0:다른 자격", "다른 자격", "0", "practical",
        "2022-02-05", "2021-12-16", None, "{}", "untouched",
    ))
    conn.commit()
    return conn


class ProstheticsResultFixTests(unittest.TestCase):
    def test_archived_primary_sources_show_written_and_final_are_different_stages(self):
        self.assertEqual(len(fix.verify_evidence()), 7)
        texts = {}
        for name in fix.OFFICIAL_FILES:
            html = (fix.EVIDENCE_DIR / name).read_text(encoding="utf-8")
            texts[name] = BeautifulSoup(html, "html.parser").get_text(" ", strip=True)
        self.assertIn("제22회 의지·보조기기사(필기)", texts["kuksiwon_2021_written_result.html"])
        self.assertIn("12월 16일(목)에 발표했다", texts["kuksiwon_2021_written_result.html"])
        self.assertIn("제23회 의지·보조기기사(필기)", texts["kuksiwon_2022_written_result.html"])
        self.assertIn("12월 14일(수)에 발표했다", texts["kuksiwon_2022_written_result.html"])
        self.assertIn("2월 15일(화)에 발표했다", texts["kuksiwon_2021_final_result.html"])
        self.assertIn("2월 21일(화)에 발표했다", texts["kuksiwon_2022_final_result.html"])
        self.assertIn("제24회 의지·보조기기사(필기)", texts["kuksiwon_2023_written_result.html"])
        self.assertIn("12월 13일(수)에 발표했다", texts["kuksiwon_2023_written_result.html"])
        self.assertIn("2024년 2월 17일(토) 시행한", texts["kuksiwon_2023_final_result.html"])
        self.assertIn("2월 27일(화)에 발표했다", texts["kuksiwon_2023_final_result.html"])
        self.assertIn("의지·보조기기사 24 2023.11.25 2023.12.13", texts["kuksiwon_past_results.html"])

    def test_only_six_result_dates_change_and_second_run_is_noop(self):
        with fake_database() as conn:
            before = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM exam_event")}
            proposal = fix.apply(conn)
            self.assertEqual(sum(r["action"] == "correct" for r in proposal), 6)
            self.assertEqual(next(r for r in proposal if r["event_id"] == "15061941:760")["action"], "already_correct")
            changed = fix.apply(conn, do_import=True)
            self.assertEqual(sum(r["action"] == "correct" for r in changed), 6)
            after = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM exam_event")}
            expected_results = {r[0]: r[-1] for r in fix.ROWS}
            for event_id, old in before.items():
                new = after[event_id]
                if event_id == "unrelated":
                    self.assertEqual(new, old)
                else:
                    self.assertEqual(new["result_date"], expected_results[event_id])
                    new["result_date"] = old["result_date"]
                    self.assertEqual(new, old)
            self.assertEqual([r["action"] for r in fix.apply(conn, do_import=True)], ["already_correct"] * 7)

    def test_unexpected_change_rolls_back_entire_batch(self):
        with fake_database() as conn:
            conn.execute("UPDATE exam_event SET result_date = '2022-02-17' WHERE id = '15061941:735'")
            conn.commit()
            with self.assertRaisesRegex(ValueError, "independently corrected"):
                fix.apply(conn, do_import=True)
            self.assertEqual(conn.execute("SELECT result_date FROM exam_event WHERE id = '15061941:174'").fetchone()[0], "2007-03-03")
            self.assertEqual(conn.execute("SELECT result_date FROM exam_event WHERE id = '15061941:735'").fetchone()[0], "2022-02-17")


if __name__ == "__main__":
    unittest.main()
