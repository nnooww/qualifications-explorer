"""Check 2027 KOFIA source integrity and safe repeat imports."""

from __future__ import annotations

import sqlite3
import unittest

from build_exam_events import INSERT_EVENT, create_schema, empty_event
from import_kofia_2027 import (
    QUALIFICATIONS,
    SOURCE_ID,
    check_catalog,
    import_events,
    make_events,
    official_rows,
)


def memory_catalog() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.execute(
        "CREATE TABLE qualification (id TEXT PRIMARY KEY, name TEXT, family TEXT, "
        "managing_body TEXT, status TEXT, registration_number TEXT)"
    )
    connection.execute(
        "CREATE TABLE source_dataset (id TEXT PRIMARY KEY, title TEXT NOT NULL, "
        "provider TEXT NOT NULL, source_url TEXT NOT NULL, raw_path TEXT NOT NULL, "
        "retrieved_at_kst TEXT NOT NULL, source_modified_at TEXT, "
        "sha256 TEXT NOT NULL, raw_row_count INTEGER NOT NULL)"
    )
    create_schema(connection)
    connection.executemany(
        "INSERT INTO qualification VALUES (?,?,?,?,?,?)",
        [
            (qid, name, "private", "한국금융투자협회", "등록완료", qid[2:])
            for qid, name, _ in QUALIFICATIONS.values()
        ],
    )
    connection.commit()
    return connection


class Kofia2027Tests(unittest.TestCase):
    def test_eighteen_threshold_eligible_complete_events(self) -> None:
        rows = official_rows()
        self.assertEqual(len(rows), 19)
        events = make_events(rows)
        self.assertEqual(len(events), 18)
        self.assertEqual(len({event["qualification_id"] for event in events}), 7)
        self.assertNotIn("P:2013-2419", {e["qualification_id"] for e in events})
        self.assertTrue(all(
            event["registration_start"] and event["registration_end"]
            and event["exam_start"] and event["result_date"]
            for event in events
        ))
        investment = [event for event in events if event["qualification_id"] == "P:2013-2421"]
        self.assertEqual([event["exam_start"] for event in investment], [
            "2027-03-07", "2027-06-20", "2027-09-05", "2027-12-19",
        ])

    def test_repeat_import_is_idempotent_and_other_source_conflict_is_rejected(self) -> None:
        connection = memory_catalog()
        try:
            check_catalog(connection)
            events = make_events(official_rows())
            with self.assertRaisesRegex(ValueError, "Financial analyst import held"):
                import_events(connection, [*events, {**events[0],
                                                    "qualification_id": "P:2013-2419"}])
            import_events(connection, events)
            import_events(connection, events)
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,)
                ).fetchone()[0], 18,
            )
            first = events[0]
            connection.execute(
                "INSERT INTO source_dataset VALUES (?,?,?,?,?,?,?,?,?)",
                ("other", "other", "other", "https://example.org", "other",
                 "2026-12-03", None, "other", 1),
            )
            conflict = empty_event("other:1", "other", 1, first["qualification_name"], {})
            conflict.update(
                qualification_id=first["qualification_id"],
                exam_start=first["exam_start"],
            )
            connection.execute(INSERT_EVENT, conflict)
            connection.commit()
            with self.assertRaisesRegex(ValueError, "conflicts with existing exam"):
                import_events(connection, events)
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,)
            ).fetchone()[0], 18)
        finally:
            connection.close()


if __name__ == "__main__":
    unittest.main()
