"""Guard the public catalog against re-adding unproven private exam dates."""

from __future__ import annotations

import json
import sqlite3
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
HELD_INITIAL = {
    "P:2010-0402", "P:2009-0203", "P:2011-0713",
    "P:2008-0202", "P:2008-0203", "P:2017-004402",
}
HELD_ADDITIONAL = {"P:2023-004792", "P:2025-006210", "P:2013-2419", "P:2010-0438"}
HELD_FINAL = {"P:2025-007004", "P:2015-004250"}
HELD = HELD_INITIAL | HELD_ADDITIONAL | HELD_FINAL
RETAINED = {"P:2014-2045", "P:2021-000946", "P:2015-002492", "P:2010-0137"}
KKF = {"P:2008-0202", "P:2008-0203", "P:2017-004402"}


class PrivateThresholdHoldTest(unittest.TestCase):
    def test_held_dates_are_absent_but_qualifications_remain(self) -> None:
        audit = json.loads((ROOT / "audit_private_existing_threshold_20261206_agent.json").read_text(encoding="utf-8"))
        self.assertEqual(
            {entry["qualification_id"] for entry in audit["entries"]
             if entry["decision"] == "hold_pending_official_cumulative_distinct_count"},
            HELD_INITIAL,
        )
        next_audit = json.loads((ROOT / "audit_private_saved_event_threshold_top15_20261206_private_next_batch.json").read_text(encoding="utf-8"))
        self.assertEqual(
            {entry["qualification_id"] for entry in next_audit["entries"]
             if entry["decision"] == "hold_pending_official_distinct_cumulative_count"},
            HELD_ADDITIONAL,
        )
        self.assertEqual(
            next(entry["decision"] for entry in next_audit["entries"]
                 if entry["qualification_id"] == "P:2010-0137"),
            "threshold_proven_by_official_unique_roster_lower_bound",
        )
        final_audit = json.loads((ROOT / "audit_gtq_ai_origin_practitioner_threshold_20261206_agent.json").read_text(encoding="utf-8"))
        self.assertEqual(
            {entry["qualification_id"] for entry in final_audit["entries"]
             if entry["decision"] == "hold_candidate_pending_official_distinct_holder_evidence"},
            HELD_FINAL,
        )
        with sqlite3.connect(ROOT / "catalog.sqlite3") as connection:
            for qid in HELD:
                self.assertEqual(connection.execute(
                    "SELECT COUNT(*) FROM qualification WHERE id=?", (qid,)
                ).fetchone()[0], 1, qid)
                self.assertEqual(connection.execute(
                    "SELECT COUNT(*) FROM exam_event WHERE qualification_id=?", (qid,)
                ).fetchone()[0], 0, qid)
            for qid in RETAINED:
                self.assertGreater(connection.execute(
                    "SELECT COUNT(*) FROM exam_event WHERE qualification_id=? AND exam_start>='2026-12-06'",
                    (qid,),
                ).fetchone()[0], 0, qid)
            for qid in KKF:
                lower_bound, verdict = connection.execute(
                    "SELECT lower_bound_count,verdict FROM qualification_acquisition_evidence "
                    "WHERE qualification_id=?", (qid,)
                ).fetchone()
                self.assertEqual((lower_bound, verdict), (0, "current_total_unknown"), qid)


if __name__ == "__main__":
    unittest.main()
