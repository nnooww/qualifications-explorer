"""Checks for the pinned TEPS annual and current-registration import."""

from __future__ import annotations

import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import import_teps_2027 as teps


class Teps2027Tests(unittest.TestCase):
    def test_pinned_issuer_rows_and_registration_mapping(self) -> None:
        annual = teps.annual_rows()
        current = teps.current_rows()
        self.assertEqual(len(annual), 21)
        self.assertEqual(annual[0]["exam"], "2027-01-09")
        self.assertEqual(annual[-1]["result"], "2027-12-10")
        self.assertEqual(current["SNULT"]["reg_start"], "2026-11-23")
        self.assertEqual(current["SNULT"]["result"], "2027-02-02")
        self.assertEqual(current["TEPS-S&W"]["exam"], "2027-02-21")
        self.assertEqual(current["TEPS-Speaking"]["result"], "2027-03-11")
        with closing(sqlite3.connect(teps.ROOT / "catalog.sqlite3")) as connection:
            events = teps.build_events(connection)
        self.assertEqual(len(events), 29)
        self.assertEqual(len({item["id"] for item in events}), 29)
        self.assertTrue(all(item["registration_start"] and item["registration_end"]
                            and item["exam_start"] and item["result_date"] for item in events))
        self.assertEqual({item["qualification_id"] for item in events
                          if "SNULT" in item["exam_title"]}, set(teps.SNULT))

    def test_import_is_idempotent_on_copy(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            copied = Path(directory) / "catalog.sqlite3"
            shutil.copyfile(teps.ROOT / "catalog.sqlite3", copied)
            with closing(sqlite3.connect(copied)) as connection:
                events = teps.build_events(connection)
                teps.import_events(connection, events)
                teps.import_events(connection, events)
                self.assertEqual(connection.execute(
                    "SELECT COUNT(*) FROM exam_event WHERE source_id IN (?, ?)",
                    (teps.SOURCE_ANNUAL, teps.SOURCE_CURRENT),
                ).fetchone()[0], 29)
