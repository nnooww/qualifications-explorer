"""Check YBM's pinned schedules and exact PQI registration mapping."""

from __future__ import annotations

import sqlite3
import unittest
from contextlib import closing

from import_ybm_it_2027 import (
    ISSUER, ROOT, SOURCES, build_events, catalog_identities, import_events,
    official_rows,
)


class YbmIt2027Tests(unittest.TestCase):
    def tiny_database(self) -> sqlite3.Connection:
        connection = sqlite3.connect(":memory:")
        with closing(sqlite3.connect(ROOT / "catalog.sqlite3")) as catalog:
            for name in ("source_dataset", "qualification", "exam_event"):
                definition = catalog.execute(
                    "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (name,),
                ).fetchone()[0]
                connection.execute(definition)
        connection.execute(
            "INSERT INTO source_dataset VALUES (?,?,?,?,?,?,?,?,?)",
            ("test-pqi", "Current PQI", "PQI", "https://www.pqi.or.kr/", "test",
             "2026-11-24T00:00:00+09:00", None, "test", 7),
        )
        line = 0
        for source in SOURCES.values():
            for number, name in source["registrations"].items():
                line += 1
                connection.execute(
                    "INSERT INTO qualification "
                    "(id,family,name,managing_body,status,registration_number,source_id,source_row) "
                    "VALUES (?,?,?,?,?,?,?,?)",
                    (f"P:{number}", "private", name, ISSUER, "등록완료",
                     number, "test-pqi", line),
                )
        connection.commit()
        return connection

    def test_official_snapshots_have_twelve_valid_2027_rounds(self) -> None:
        for key, source in SOURCES.items():
            with self.subTest(key=key):
                rows = official_rows(source)
                self.assertEqual(len(rows), 12)
                self.assertEqual([row["round"] for row in rows], list(source["rounds"]))
                self.assertTrue(all(row["registration_end"] < row["exam_date"] for row in rows))
                self.assertTrue(all(row["result_timing"] == "시험종료 즉시" for row in rows))
        self.assertEqual(official_rows(SOURCES["cos"])[0]["exam_date"], "2027-01-09")
        self.assertEqual(official_rows(SOURCES["cos_pro"])[0]["exam_date"], "2027-01-23")
        self.assertEqual(official_rows(SOURCES["data"])[-1]["exam_date"], "2027-12-18")

    def test_import_maps_seven_registrations_and_is_idempotent(self) -> None:
        connection = self.tiny_database()
        try:
            for _ in range(2):
                for source in SOURCES.values():
                    identities = catalog_identities(connection, source)
                    events = build_events(source, official_rows(source), identities)
                    import_events(connection, source, events)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0], 84)
            self.assertEqual(connection.execute(
                "SELECT COUNT(DISTINCT qualification_id) FROM exam_event"
            ).fetchone()[0], 7)
            self.assertEqual(connection.execute(
                "SELECT exam_start FROM exam_event WHERE qualification_id=? "
                "ORDER BY exam_start LIMIT 1", ("P:2021-002223",),
            ).fetchone()[0], "2027-01-09")
        finally:
            connection.close()

    def test_wrong_issuer_is_rejected(self) -> None:
        connection = self.tiny_database()
        try:
            connection.execute(
                "UPDATE qualification SET managing_body=? WHERE id=?",
                ("다른 기관", "P:2021-003229"),
            )
            with self.assertRaisesRegex(ValueError, "identity changed"):
                catalog_identities(connection, SOURCES["data"])
        finally:
            connection.close()


if __name__ == "__main__":
    unittest.main()
