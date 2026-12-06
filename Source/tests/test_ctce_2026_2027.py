"""Verify CTCE's annual PDF is separated by qualification and grade."""

from __future__ import annotations

import sqlite3
import unittest
from contextlib import closing

import import_ctce_2026_2027 as ctce


class Ctce2026And2027Tests(unittest.TestCase):
    def test_annual_pdf_keeps_cdt_instructor_and_adt_distinct(self) -> None:
        rows = ctce.annual_rows()
        self.assertEqual(len(rows), 19)
        self.assertEqual([(row["kind"], row["grade_scope"]) for row in rows[:3]],
                         [("CDT", "지도사")] * 3)
        self.assertEqual({row["kind"] for row in rows[3:15]}, {"CDT"})
        self.assertEqual({row["kind"] for row in rows[15:]}, {"ADT"})
        self.assertEqual(rows[3]["exam_date"], "2027-01-16")
        self.assertEqual(rows[-1]["exam_date"], "2027-12-18")
        with closing(sqlite3.connect(ctce.ROOT / "catalog.sqlite3")) as connection:
            ctce.catalog_identities(connection)
        events = [ctce.event_for(row, ctce.SOURCES["annual"], index)
                  for index, row in enumerate(rows, start=1)]
        self.assertEqual({event["qualification_id"] for event in events[:15]},
                         {"P:2016-005355"})
        self.assertEqual({event["qualification_id"] for event in events[15:]},
                         {"P:2016-005354"})
        self.assertTrue(all("지도사" in event["exam_kind"] for event in events[:3]))
        self.assertTrue(all("1급, 2급, 3급" in event["exam_kind"]
                            for event in events[3:]))

    def test_december_notices_omit_impossible_adt_result(self) -> None:
        cdt = ctce.current_notice("CDT")
        adt = ctce.current_notice("ADT")
        self.assertEqual((cdt["exam_date"], cdt["result_date"]),
                         ("2026-12-19", "2027-01-08"))
        self.assertEqual((adt["exam_date"], adt["result_date"]),
                         ("2026-12-19", None))

    def test_saved_source_counts_and_pinned_hashes(self) -> None:
        with closing(sqlite3.connect(ctce.ROOT / "catalog.sqlite3")) as connection:
            for key, expected_count in (("annual", 19), ("cdt_2026", 1), ("adt_2026", 2)):
                source = ctce.SOURCES[key]
                count = connection.execute(
                    "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (source["id"],)
                ).fetchone()[0]
                digest = connection.execute(
                    "SELECT sha256 FROM source_dataset WHERE id=?", (source["id"],)
                ).fetchone()[0]
                self.assertEqual(count, expected_count)
                self.assertEqual(digest, source["sha"])


if __name__ == "__main__":
    unittest.main()
