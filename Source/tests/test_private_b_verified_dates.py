"""Check official, registration-matched December private examination rows."""

from __future__ import annotations

import sqlite3
import unittest
from contextlib import closing

import import_kaeia_erp_2026_dec as erp
import import_khca_hospital_coordinator_2026_dec as hospital


class PrivateBVerifiedDateTests(unittest.TestCase):
    def test_erp_exact_grades_and_phases(self) -> None:
        rows = erp.official_rows()
        self.assertEqual(len(rows), 4)
        self.assertEqual({(row["grade"], row["phase"]) for row in rows}, {
            ("1급", "written"), ("1급", "practical"),
            ("2급", "written"), ("2급", "practical"),
        })
        self.assertEqual({row["exam_start"] for row in rows}, {"2026-12-06"})
        self.assertIn("2027 fixed dates not yet published", erp.next_year_status())
        with closing(sqlite3.connect(erp.ROOT / "catalog.sqlite3")) as connection:
            identity = erp.catalog_identity(connection)
            events = erp.build_events(rows, identity)
            self.assertEqual({event["qualification_id"] for event in events}, {erp.QUALIFICATION_ID})
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (erp.SOURCE_ID,)
            ).fetchone()[0], 4)

    def test_hospital_92nd_round(self) -> None:
        row = hospital.official_row()
        self.assertEqual((row["round"], row["exam_start"]), (92, "2026-12-06"))
        with closing(sqlite3.connect(hospital.ROOT / "catalog.sqlite3")) as connection:
            identity = hospital.catalog_identity(connection)
            event = hospital.build_event(row, identity)
            self.assertEqual(event["qualification_id"], hospital.QUALIFICATION_ID)
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (hospital.SOURCE_ID,)
            ).fetchone()[0], 1)

    def test_stored_source_hashes_match_reviewed_originals(self) -> None:
        with closing(sqlite3.connect(erp.ROOT / "catalog.sqlite3")) as connection:
            for source_id, digest in (
                (erp.SOURCE_ID, erp.EXPECTED_NOTICE_SHA256),
                (hospital.SOURCE_ID, hospital.EXPECTED_IMAGE_SHA256),
            ):
                stored = connection.execute(
                    "SELECT sha256 FROM source_dataset WHERE id=?", (source_id,)
                ).fetchone()
                self.assertIsNotNone(stored)
                self.assertEqual(stored[0], digest)


if __name__ == "__main__":
    unittest.main()
