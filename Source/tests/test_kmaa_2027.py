"""Check KMAA's pinned 2027 calendar and PQI acquisition threshold."""

import sqlite3
import unittest

import import_kmaa_2027 as kmaa


class Kmaa2027Tests(unittest.TestCase):
    def test_six_practical_rounds_and_acquisition_threshold(self):
        rounds = kmaa.calendar()
        self.assertEqual(len(rounds), 6)
        self.assertEqual(tuple(r["exam_date"] for r in rounds), kmaa.EXPECTED_EXAMS)
        with sqlite3.connect(kmaa.ROOT / "catalog.sqlite3") as connection:
            self.assertEqual(kmaa.verify_qualifications(connection), {
                "P:2014-2045": 1548,
            })
        events = kmaa.build_events(rounds)
        self.assertEqual(len(events), 6)
        self.assertEqual({e["qualification_id"] for e in events}, {"P:2014-2045"})
        self.assertTrue(all(e["registration_start"] and e["registration_end"]
                            and e["result_date"] for e in events))

    def test_import_is_repeatable_on_copy(self):
        with sqlite3.connect(kmaa.ROOT / "catalog.sqlite3") as source, \
                sqlite3.connect(":memory:") as target:
            source.backup(target)
            events = kmaa.build_events(kmaa.calendar())
            with self.assertRaisesRegex(ValueError, "Only threshold-verified"):
                kmaa.apply(target, [*events, {**events[0], "qualification_id": "P:2010-0402"}])
            for _ in range(2):
                kmaa.apply(target, events)
            self.assertEqual(target.execute(
                "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (kmaa.SOURCE_ID,),
            ).fetchone()[0], 6)
            self.assertIsNone(target.execute("PRAGMA foreign_key_check").fetchone())


if __name__ == "__main__":
    unittest.main()
