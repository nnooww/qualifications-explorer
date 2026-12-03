import sqlite3
import unittest

from import_kkf_other_dec2026 import SOURCES, build_events, official_rows


class KkfOtherDecemberTests(unittest.TestCase):
    def setUp(self):
        self.connection = sqlite3.connect(":memory:")
        self.connection.execute(
            "CREATE TABLE qualification (id TEXT, name TEXT, managing_body TEXT, "
            "registration_number TEXT, status TEXT, family TEXT)"
        )
        self.connection.execute(
            "CREATE TABLE exam_event (id TEXT, qualification_id TEXT, exam_start TEXT, "
            "exam_location TEXT, source_id TEXT)"
        )
        for qualification_id, name, _, _ in SOURCES.values():
            self.connection.execute(
                "INSERT INTO qualification VALUES (?,?,?,?,?,?)",
                (qualification_id, name, "사단법인한국애견연맹", qualification_id[2:], "등록완료", "private"),
            )

    def test_all_five_pinned_issuer_lists_have_valid_future_events(self):
        events = [event for tab in SOURCES for event in build_events(self.connection, tab, official_rows(tab))]
        self.assertEqual(len(events), 20)
        self.assertEqual({event["qualification_id"] for event in events}, {entry[0] for entry in SOURCES.values()})
        self.assertEqual(
            [(event["exam_start"], event["phase"]) for event in events if event["qualification_id"] == "P:2020-002666"],
            [("2026-12-12", "practical"), ("2026-12-19", "written")],
        )

    def test_different_source_cannot_duplicate_same_exam_and_venue(self):
        rows = official_rows(2)
        self.connection.execute(
            "INSERT INTO exam_event VALUES (?,?,?,?,?)",
            ("previous", "P:2008-0203", rows[0]["exam_start"], rows[0]["venue"], "previous-source"),
        )
        with self.assertRaisesRegex(ValueError, "another official source"):
            build_events(self.connection, 2, rows)


if __name__ == "__main__":
    unittest.main()
