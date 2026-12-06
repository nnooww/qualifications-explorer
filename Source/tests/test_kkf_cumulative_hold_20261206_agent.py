"""Do not turn KKF annual counts into verified distinct-person totals."""

from __future__ import annotations

import sqlite3
import unittest

import apply_kkf_cumulative_2024_2025 as kkf


class KkfCumulativeHoldTests(unittest.TestCase):
    def test_existing_evidence_is_replaced_with_unknown_on_copy(self) -> None:
        with sqlite3.connect(kkf.ROOT / "catalog.sqlite3") as source, \
                sqlite3.connect(":memory:") as target:
            source.backup(target)
            report = kkf.build_report(target)
            self.assertEqual(report["verdict"], "current_total_unknown")
            self.assertEqual({row["qualification_id"]: row["largest_reported_annual_count"]
                              for row in report["rows"]},
                             {"P:2008-0203": 972, "P:2008-0202": 636,
                              "P:2017-004402": 732})
            with self.assertRaisesRegex(ValueError, "cannot prove"):
                kkf.apply(target, {**report, "verdict": "over_1000_verified"})
            kkf.apply(target, report)
            for row in report["rows"]:
                self.assertEqual(target.execute(
                    "SELECT lower_bound_count,verdict FROM qualification_acquisition_evidence "
                    "WHERE qualification_id=?", (row["qualification_id"],)
                ).fetchone(), (0, "current_total_unknown"))
            self.assertEqual(target.execute("PRAGMA foreign_key_check").fetchall(), [])


if __name__ == "__main__":
    unittest.main()
