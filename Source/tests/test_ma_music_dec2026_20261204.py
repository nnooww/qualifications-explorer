"""Check the December music notice's four instrument links and import shape."""

import json
import sqlite3
import unittest
from contextlib import closing

from build_exam_events import create_schema
from import_ma_music_dec2026_20261204 import (
    AUDIT,
    INSTRUMENTS,
    ROOT,
    build_event,
    catalog_identities,
    import_events,
    reviewed_notice,
)


def _prepared_events():
    notice = reviewed_notice()
    with closing(sqlite3.connect(f"file:{ROOT / 'catalog.sqlite3'}?mode=ro", uri=True)) as connection:
        identities = catalog_identities(connection)
    events = [build_event(notice, name, identities[name], n)
              for n, name in enumerate(INSTRUMENTS, start=1)]
    return notice, identities, events


class MusicDecember2026Tests(unittest.TestCase):
    def test_issuer_attachment_and_catalog_agree_on_four_registered_instruments(self):
        notice, identities, events = _prepared_events()
        self.assertEqual(notice["application_instruments"], list(INSTRUMENTS))
        self.assertEqual(set(identities), set(INSTRUMENTS))
        self.assertEqual({event["qualification_id"] for event in events}, {
            "P:2013-1581", "P:2013-2672", "P:2013-2671", "P:2013-2673"
        })
        self.assertEqual({event["exam_start"] for event in events}, {"2026-12-26"})
        self.assertEqual({event["registration_start"] for event in events}, {"2026-12-14"})
        self.assertEqual({event["registration_end"] for event in events}, {"2026-12-18"})
        self.assertTrue(all(event["result_date"] is None for event in events))
        audit = json.loads(AUDIT.read_text(encoding="utf-8"))
        self.assertEqual(audit["catalog_writes"], 4 if audit["imported"] else 0)
        self.assertEqual(audit["application_extraction"]["instruments_in_application"], list(INSTRUMENTS))

    def test_four_events_insert_once_with_separate_source_rows_and_no_result_date(self):
        _, identities, events = _prepared_events()
        with closing(sqlite3.connect(":memory:")) as connection:
            connection.execute("CREATE TABLE qualification (id TEXT PRIMARY KEY)")
            connection.execute("""CREATE TABLE source_dataset (
                id TEXT PRIMARY KEY, title TEXT, provider TEXT, source_url TEXT,
                raw_path TEXT, retrieved_at_kst TEXT, source_modified_at TEXT,
                sha256 TEXT, raw_row_count INTEGER)""")
            for identity in identities.values():
                connection.execute("INSERT INTO qualification(id) VALUES (?)", (identity["id"],))
            create_schema(connection)
            import_events(connection, events)
            import_events(connection, events)
            rows = connection.execute(
                "SELECT source_row,qualification_id,exam_start,result_date,raw_payload_json "
                "FROM exam_event ORDER BY source_row"
            ).fetchall()
            self.assertEqual(len(rows), 4)
            self.assertEqual([row[0] for row in rows], [1, 2, 3, 4])
            self.assertEqual({row[1] for row in rows}, {identity["id"] for identity in identities.values()})
            self.assertTrue(all(row[2] == "2026-12-26" and row[3] is None for row in rows))
            self.assertTrue(all(json.loads(row[4])["performance_time_notification_date"] == "2026-12-24"
                                for row in rows))
            self.assertEqual(connection.execute("SELECT raw_row_count FROM source_dataset").fetchone()[0], 4)


if __name__ == "__main__":
    unittest.main()
