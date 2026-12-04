"""Keep the FDA no-date note tied to the pinned issuer pages."""

from __future__ import annotations

import hashlib
import json
import re
import sys
import unittest
from pathlib import Path

from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "web"))
import server


class FdaUnpublishedScheduleTests(unittest.TestCase):
    def test_pinned_issuer_pages_support_no_future_date_note(self) -> None:
        audit = json.loads((ROOT / "audit_fda_unpublished_2027_20261204.json")
                           .read_text(encoding="utf-8"))
        home = (ROOT / audit["home_raw_path"]).read_bytes()
        annual = (ROOT / audit["annual_schedule_raw_path"]).read_bytes()
        self.assertEqual(hashlib.sha256(home).hexdigest(), audit["home_sha256"])
        self.assertEqual(hashlib.sha256(annual).hexdigest(), audit["annual_schedule_sha256"])
        home_text = BeautifulSoup(home, "html.parser").get_text(" ", strip=True)
        self.assertIn("올해 시험 일정이 모두 종료되었습니다.", home_text)
        self.assertIn("내년 시험 일정은 추후 공지하도록 하겠습니다.", home_text)
        rows = []
        for tr in BeautifulSoup(annual, "html.parser").find_all("tr"):
            cells = [cell.get_text(" ", strip=True) for cell in
                     tr.find_all(["th", "td"], recursive=False)]
            if cells and re.fullmatch(r"\d+", cells[0]):
                rows.append(cells)
        self.assertEqual([row[0] for row in rows], ["10", "11", "12"])
        self.assertTrue(all(re.search(r"2026-\d\d-\d\d", row[4]) for row in rows))

    def test_display_note_targets_existing_registration_id(self) -> None:
        note = json.loads((ROOT / "private_fda_schedule_note_20261204.json")
                          .read_text(encoding="utf-8"))["by_qualification"]
        self.assertEqual(list(note), ["P:2020-001066"])
        self.assertEqual(note["P:2020-001066"]["status_label"],
                         "일정 공개 안됨")
        self.assertEqual(note["P:2020-001066"]["kind"], "issuer_schedule_page")
        self.assertEqual(note["P:2020-001066"]["url"], "https://fda.kicpa.or.kr/")
        self.assertEqual(server.schedule_date_state(
            "unsupported", False, note["P:2020-001066"],
            qualification_id="P:2020-001066",
        ), "checked_no_date")


if __name__ == "__main__":
    unittest.main()
