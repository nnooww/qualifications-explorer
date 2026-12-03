"""Verify the issuer's two course-specific hospital-accompaniment exams."""

import sqlite3
import unittest

import import_kyopyeong_hospital_dec2026 as importer


class KyopyeongHospitalDecemberTests(unittest.TestCase):
    def test_pinned_notice_only_yields_the_two_published_days(self):
        rows = importer.events()
        self.assertEqual([row["exam_start"] for row in rows],
                         ["2026-12-16", "2026-12-19"])
        self.assertTrue(all(row["result_date"] == row["exam_start"] for row in rows))
        self.assertTrue(all(row["registration_start"] is None for row in rows))

    def test_repeat_import_keeps_two_source_rows(self):
        with sqlite3.connect(importer.ROOT / "catalog.sqlite3") as source, \
                sqlite3.connect(":memory:") as target:
            source.backup(target)
            importer.catalog_identity(target)
            for _ in range(2):
                importer.apply(target, importer.events())
            self.assertEqual(target.execute(
                "SELECT COUNT(*) FROM exam_event WHERE source_id=?",
                (importer.SOURCE_ID,),
            ).fetchone()[0], 2)
            self.assertIsNone(target.execute("PRAGMA foreign_key_check").fetchone())


if __name__ == "__main__":
    unittest.main()
