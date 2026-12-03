"""The 2025 historical total cannot prove a 2026 low-volume exclusion."""

import sqlite3
import unittest

from collect_acquisition_yearbook_2025 import ROOT, collect


class AcquisitionYearbook2025Tests(unittest.TestCase):
    def test_historical_low_count_stays_visible_pending_current_total(self):
        with sqlite3.connect(ROOT / "catalog.sqlite3") as connection:
            audit = collect(connection)
        by_id = {item["qualification_id"]: item for item in audit["evidence"]}
        low = by_id["NT:기술사:공장관리기술사"]
        high = by_id["NT:기사:가스기사"]
        self.assertEqual((low["lower_bound_count"], low["verdict"]),
                         (345, "current_total_unknown"))
        self.assertEqual((high["lower_bound_count"], high["verdict"]),
                         (13664, "over_1000_verified"))
        self.assertEqual(audit["over_1000_verified"], 352)
        cross_route_only = [row for row in audit["evidence"]
                            if row["route_sum_count"] > 1000
                            and row["lower_bound_count"] <= 1000]
        self.assertEqual(len(cross_route_only), 4)
        self.assertTrue(all(row["verdict"] == "current_total_unknown"
                            for row in cross_route_only))
        self.assertEqual(audit["excluded_now"], 0)


if __name__ == "__main__":
    unittest.main()
