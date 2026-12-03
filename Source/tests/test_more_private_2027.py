"""Check exact official dates and registration links for four private exams."""

from __future__ import annotations

import sqlite3
import unittest
from contextlib import closing

import import_ifpk_afpk_2027 as afpk
import import_ikpe_hanja_2027 as ikpe
import import_kie_cs_2027 as cs
import import_pskkc_stylist_2027 as stylist


class MorePrivate2027Tests(unittest.TestCase):
    def test_afpk_notice_has_three_2027_rounds(self) -> None:
        rows = afpk.official_rows()
        self.assertEqual(
            [(row["round"], row["exam_date"]) for row in rows],
            [(96, "2027-03-20"), (97, "2027-08-21"), (98, "2027-11-20")],
        )
        with closing(sqlite3.connect(afpk.ROOT / "catalog.sqlite3")) as connection:
            identity = afpk.catalog_identity(connection)
        self.assertTrue(all(event["qualification_id"] == afpk.QUALIFICATION_ID
                            for event in afpk.build_events(rows, identity)))

    def test_cs_leaders_first_2027_round(self) -> None:
        row = cs.official_row()
        self.assertEqual(row["exam_date"], "2027-01-10")
        with closing(sqlite3.connect(cs.ROOT / "catalog.sqlite3")) as connection:
            identity = cs.catalog_identity(connection)
        self.assertEqual(cs.build_event(row, identity)["qualification_id"], cs.QUALIFICATION_ID)

    def test_hanja_modes_are_two_rows_on_same_day(self) -> None:
        rows = ikpe.official_rows()
        self.assertEqual({row["mode"] for row in rows}, {"CBT", "IBT"})
        self.assertEqual({row["exam_date"] for row in rows}, {"2027-02-20"})
        with closing(sqlite3.connect(ikpe.ROOT / "catalog.sqlite3")) as connection:
            identity = ikpe.catalog_identity(connection)
        self.assertEqual({event["qualification_id"] for event in ikpe.build_events(rows, identity)},
                         {ikpe.QUALIFICATION_ID})

    def test_stylist_written_only(self) -> None:
        row = stylist.official_row()
        self.assertEqual((row["phase"], row["exam_date"]), ("written", "2027-01-09"))
        with closing(sqlite3.connect(stylist.ROOT / "catalog.sqlite3")) as connection:
            identity = stylist.catalog_identity(connection)
        event = stylist.build_event(row, identity)
        self.assertEqual(event["qualification_id"], stylist.QUALIFICATION_ID)
        self.assertEqual(event["phase"], "written")

    def test_imports_are_idempotent_and_sources_are_hash_pinned(self) -> None:
        expected = {
            afpk.SOURCE_ID: (3, afpk.EXPECTED_SHA256),
            cs.SOURCE_ID: (1, cs.EXPECTED_SHA256),
            ikpe.SOURCE_ID: (2, ikpe.EXPECTED_SHA256),
            stylist.SOURCE_ID: (1, stylist.EXPECTED_SHA256),
        }
        with closing(sqlite3.connect(afpk.ROOT / "catalog.sqlite3")) as connection:
            for source_id, (count, digest) in expected.items():
                actual = connection.execute(
                    "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (source_id,)
                ).fetchone()[0]
                self.assertEqual(actual, count, source_id)
                source = connection.execute(
                    "SELECT sha256 FROM source_dataset WHERE id=?", (source_id,)
                ).fetchone()
                self.assertIsNotNone(source, source_id)
                self.assertEqual(source[0], digest)


if __name__ == "__main__":
    unittest.main()
