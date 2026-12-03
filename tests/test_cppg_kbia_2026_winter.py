"""Check the pinned official winter notices and their catalog links."""

import sqlite3
import unittest

import import_cppg_2026_49 as cppg
import import_kbia_cafe_2026_winter as cafe


class CppgKbiaWinterTests(unittest.TestCase):
    def test_cppg_official_round_and_current_registration(self):
        row = cppg.official_row()
        self.assertEqual(row, {
            "round": 49, "registration_start": "2026-10-07",
            "registration_end": "2026-11-25", "exam_date": "2026-12-06",
            "result_date": "2026-12-23",
        })
        with sqlite3.connect(cppg.ROOT / "catalog.sqlite3") as connection:
            identity = cppg.catalog_identity(connection)
            event = cppg.build_event(row, identity)
            saved = connection.execute(
                "SELECT exam_start,result_date,source_record_url FROM exam_event WHERE id=?",
                (event["id"],),
            ).fetchone()
        self.assertEqual(tuple(saved), ("2026-12-06", "2026-12-23", cppg.SOURCE_URL))

    def test_cafe_announced_venues_and_inconsistent_results(self):
        rows, excluded = cafe.official_rows()
        events = cafe.build_events(rows)
        self.assertEqual(sum(map(len, events.values())), 18)
        self.assertEqual(len(excluded), 2)
        self.assertTrue(all(item["reason"] == "chronology_conflict" for item in excluded))
        identifiers = {event["qualification_id"]
                       for page_events in events.values() for event in page_events}
        self.assertEqual(identifiers, {
            "P:2015-000114", "P:2015-000120", "P:2015-000100", "P:2025-002982",
        })
        with sqlite3.connect(cafe.ROOT / "catalog.sqlite3") as connection:
            cafe.catalog_identities(connection, rows)
            for page, page_events in events.items():
                saved = connection.execute(
                    "SELECT COUNT(*) FROM exam_event WHERE source_id=?",
                    (f"kbia-cafe-2026-p{page}",),
                ).fetchone()[0]
                self.assertEqual(saved, len(page_events))


if __name__ == "__main__":
    unittest.main()
