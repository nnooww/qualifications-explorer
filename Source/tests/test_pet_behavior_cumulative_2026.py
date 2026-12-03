from __future__ import annotations

import sys
import unittest
from contextlib import closing
from pathlib import Path

import apply_pet_behavior_cumulative_2026 as pet

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
import search_index
import server


class PetBehaviorCumulativeTests(unittest.TestCase):
    def test_official_total_and_final_result_timing(self):
        self.assertEqual(pet.verified_evidence()["total"], 634)

    def test_verified_low_total_is_hidden_from_search(self):
        with closing(server.connect()) as connection:
            row = connection.execute(
                "SELECT lower_bound_count,verdict,source_url "
                "FROM qualification_acquisition_evidence WHERE qualification_id=?",
                (pet.QUALIFICATION_ID,),
            ).fetchone()
            visible = connection.execute(
                "SELECT q.id FROM qualification q WHERE q.id=? AND "
                + search_index.visible_qualification_sql(connection),
                (pet.QUALIFICATION_ID,),
            ).fetchone()
            matches = search_index.search_ids(connection, "반려동물행동지도사")
        self.assertEqual((row["lower_bound_count"], row["verdict"], row["source_url"]),
                         (634, "at_or_below_1000_verified", pet.OFFICIAL_URL))
        self.assertIsNone(visible)
        self.assertNotIn(pet.QUALIFICATION_ID, matches)


if __name__ == "__main__":
    unittest.main()
