"""Keep official calendars while holding unproven registration numbers."""

from __future__ import annotations

import sqlite3
import unittest

import import_fta_origin_2027 as fta
import import_kbi_2027 as kbi


class AdditionalPrivateThresholdImportGuards(unittest.TestCase):
    def test_kbi_keeps_other_official_events_but_not_tpac(self) -> None:
        source_rows = kbi.official_rows()
        self.assertEqual(len(source_rows), 33)
        events = kbi.make_events(source_rows)
        self.assertEqual(len(events), 31)
        self.assertNotIn("P:2023-004792", {e["qualification_id"] for e in events})
        with sqlite3.connect(":memory:") as connection:
            with self.assertRaisesRegex(ValueError, "TPAC import held"):
                kbi.import_events(connection, [*events, {**events[0],
                                                        "qualification_id": "P:2023-004792"}])

    def test_fta_keeps_issuer_rows_for_audit_but_imports_neither(self) -> None:
        fta.check_sources()
        with sqlite3.connect(":memory:") as connection:
            connection.execute("CREATE TABLE qualification (id TEXT, name TEXT, "
                               "managing_body TEXT, status TEXT, "
                               "registration_number TEXT, family TEXT)")
            connection.executemany("INSERT INTO qualification VALUES (?,?,?,?,?,?)", [
                (qid, name, fta.PROVIDER, "등록완료", registration, "private")
                for qid, name, registration, _, _ in fta.QUALIFICATIONS
            ])
            events = fta.build_events(connection)
            self.assertEqual(events, [])
            for qid, *_ in fta.QUALIFICATIONS:
                with self.assertRaisesRegex(ValueError, "Origin exam import held"):
                    fta.import_events(connection, [{"qualification_id": qid}])
            with self.assertRaisesRegex(ValueError, "No origin exam"):
                fta.import_events(connection, events)


if __name__ == "__main__":
    unittest.main()
