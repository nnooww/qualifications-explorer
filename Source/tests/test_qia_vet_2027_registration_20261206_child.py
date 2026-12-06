"""Check the pinned QIA notice and the isolated, single-event update."""

import json
import sqlite3
import unittest

from import_qia_vet_2027_registration_20261206_child import (
    EVENT_ID,
    NOTICE_URL,
    SOURCE_ID,
    apply,
    audited_event,
    official_record,
)


class QiaVeterinarianRegistrationTest(unittest.TestCase):
    def test_official_html_and_pdf_agree(self):
        record = official_record()
        self.assertEqual(record["qualification_id"], "NP:수의사")
        self.assertEqual(record["exam_start"], "2027-01-15")
        self.assertEqual(
            (record["registration_start"], record["registration_end"]),
            ("2026-11-16", "2026-11-20"),
        )
        self.assertIsNone(record["result_date"])
        self.assertIn("이전", record["result_deadline_raw"])

    def test_applies_only_registration_and_preserves_unknown_result(self):
        connection = sqlite3.connect(":memory:")
        connection.executescript(
            "CREATE TABLE source_dataset (id TEXT PRIMARY KEY,title TEXT,source_url TEXT,"
            "raw_path TEXT,retrieved_at_kst TEXT,sha256 TEXT);"
            "CREATE TABLE exam_event (id TEXT PRIMARY KEY,source_id TEXT,qualification_id TEXT,"
            "exam_start TEXT,registration_start TEXT,registration_end TEXT,result_date TEXT,"
            "raw_payload_json TEXT,source_record_url TEXT,online_registration_raw TEXT,"
            "online_registration_start TEXT,online_registration_end TEXT,"
            "in_person_registration_raw TEXT,in_person_registration_start TEXT,"
            "in_person_registration_end TEXT);"
        )
        connection.execute("INSERT INTO source_dataset(id) VALUES (?)", (SOURCE_ID,))
        connection.execute(
            "INSERT INTO exam_event(id,source_id,qualification_id,exam_start,raw_payload_json) "
            "VALUES (?,?,?,?,?)",
            (EVENT_ID, SOURCE_ID, "NP:수의사", "2027-01-15", "{}"),
        )
        event = audited_event(connection)
        apply(connection, event, official_record())
        row = connection.execute(
            "SELECT registration_start,registration_end,result_date,source_record_url,"
            "raw_payload_json FROM exam_event WHERE id=?", (EVENT_ID,)
        ).fetchone()
        self.assertEqual(row[:4], ("2026-11-16", "2026-11-20", None, NOTICE_URL))
        self.assertEqual(json.loads(row[4])["result_deadline_raw"], "2027. 1. 22.(금) 이전")
        self.assertEqual(connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
