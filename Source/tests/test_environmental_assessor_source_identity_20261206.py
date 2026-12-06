"""Do not attribute Q-Net auctioneer schedules to 환경영향평가사."""

from __future__ import annotations

import json
import sqlite3
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "web"))
import server


class EnvironmentalAssessorSourceIdentityTests(unittest.TestCase):
    def test_wrong_qnet_item_is_rejected_and_status_is_unverified(self) -> None:
        with sqlite3.connect(ROOT / "catalog.sqlite3") as connection:
            qnet = connection.execute(
                "SELECT qualification_id,qnet_name FROM qnet_catalog_map "
                "WHERE qnet_code='9696'"
            ).fetchone()
        self.assertEqual(qnet, ("QN:S:9696", "경매사(청과)"))

        status, payload = server.api_payload(
            "/api/qualifications/NP%3A환경영향평가사", {}
        )
        self.assertEqual(int(status), 200)
        qualification = payload["qualification"]
        lookup = qualification["schedule_lookup"]
        self.assertIsNone(qualification["next_exam_start"])
        self.assertEqual(lookup["date_state"], "unverified")
        self.assertEqual(lookup["source_kind"], "provider_access_limited")
        self.assertIn("keiti.re.kr", lookup["source_url"])
        self.assertNotIn("jmCd=9696", lookup["source_url"])

        audit = json.loads((ROOT / "audit_national_high_demand_no_new_date_20261205.json")
                           .read_text(encoding="utf-8"))
        item = next(row for row in audit["items"]
                    if row["qualification_id"] == "NP:환경영향평가사")
        self.assertEqual(item["2027_schedule_status"], "unverified_due_portal_access")
        self.assertIn("keiti.re.kr", item["official_url"])


if __name__ == "__main__":
    unittest.main()
