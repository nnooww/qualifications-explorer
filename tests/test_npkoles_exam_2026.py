from __future__ import annotations

import sqlite3
import unittest
from contextlib import closing

import import_npkoles_exam_2026 as npkoles


class Npkoles2026ExamTests(unittest.TestCase):
    def test_official_exam_calendar_and_identity_mapping(self):
        names, windows = npkoles.official_calendar()
        self.assertEqual({weeks: len(values) for weeks, values in names.items()},
                         {4: 13, 5: 116, 6: 3})
        self.assertEqual({weeks: len(values) for weeks, values in windows.items()},
                         {4: 9, 5: 10, 6: 11})
        self.assertEqual(windows[4][0]["exam_start"], "2026-11-16")
        self.assertEqual(windows[6][-1]["exam_end"], "2027-02-08")
        with closing(sqlite3.connect(npkoles.ROOT / "catalog.sqlite3")) as connection:
            matched, unresolved = npkoles.catalog_matches(connection, names)
        self.assertEqual(len(matched), 131)
        self.assertEqual(unresolved, ["CS고객관리전문가"])
        events = npkoles.build_events(names, windows, matched)
        self.assertEqual(len(events), 1300)
        self.assertEqual(len({event["id"] for event in events}), 1300)
        self.assertTrue(all(event["phase"] == "unspecified" for event in events))
        self.assertTrue(all(not event["registration_start"] for event in events))
        self.assertTrue(all(not event["result_date"] for event in events))

    def test_saved_events_keep_exact_registration_and_official_source(self):
        with closing(sqlite3.connect(npkoles.ROOT / "catalog.sqlite3")) as connection:
            count, qualifications, first, last = connection.execute(
                "SELECT COUNT(*),COUNT(DISTINCT qualification_id),MIN(exam_start),MAX(exam_end) "
                "FROM exam_event WHERE source_id=?", (npkoles.SOURCE_ID,)
            ).fetchone()
            bad_identity = connection.execute(
                "SELECT COUNT(*) FROM exam_event e JOIN qualification q ON q.id=e.qualification_id "
                "WHERE e.source_id=? AND (q.managing_body<>? OR q.status<>'등록완료' "
                "OR q.website NOT LIKE '%npkoles.kr%')",
                (npkoles.SOURCE_ID, npkoles.ISSUER),
            ).fetchone()[0]
            source_url = connection.execute(
                "SELECT source_url FROM source_dataset WHERE id=?", (npkoles.SOURCE_ID,)
            ).fetchone()[0]
            fk_errors = connection.execute("PRAGMA foreign_key_check").fetchall()
        self.assertEqual((count, qualifications, first, last),
                         (1300, 131, "2026-11-16", "2027-02-08"))
        self.assertEqual(bad_identity, 0)
        self.assertEqual(source_url, npkoles.SOURCE_URL)
        self.assertEqual(fk_errors, [])


if __name__ == "__main__":
    unittest.main()
