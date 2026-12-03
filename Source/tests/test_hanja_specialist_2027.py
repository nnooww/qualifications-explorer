"""Check the official 94th specialist exam and its PQI registration."""

from __future__ import annotations

import sqlite3
import unittest
from contextlib import closing

from import_hanja_specialist_2027 import (
    QUALIFICATION_ID, ROOT, build_event, catalog_identity, official_exam_day,
)


class HanjaSpecialist2027Tests(unittest.TestCase):
    def test_official_page_states_exact_future_day(self) -> None:
        self.assertEqual(official_exam_day(), "2027-02-27")

    def test_only_exact_issuer_registration_is_linked(self) -> None:
        with closing(sqlite3.connect(ROOT / "catalog.sqlite3")) as connection:
            identity = catalog_identity(connection)
            self.assertEqual(identity["id"], QUALIFICATION_ID)
            event = build_event(official_exam_day(), identity)
        self.assertEqual(event["qualification_id"], QUALIFICATION_ID)
        self.assertEqual(event["exam_start"], "2027-02-27")
        self.assertIsNone(event["registration_start"])
        self.assertIsNone(event["result_date"])


if __name__ == "__main__":
    unittest.main()
