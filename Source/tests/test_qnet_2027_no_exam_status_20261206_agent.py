"""Keep Q-Net's confirmed 2027 non-exams distinct from unpublished dates."""

from __future__ import annotations

import hashlib
from pathlib import Path
import sys
import unittest

import fitz


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "web"))
import server


EVEN_YEAR_ONLY = {
    "NT:기사:프레스금형기사": "프레스금형기사",
    "NT:산업기사:궤도장비정비산업기사": "궤도장비정비산업기사",
    "NT:산업기사:제품디자인산업기사": "제품디자인산업기사",
    "NT:산업기사:광학기기산업기사": "광학기기산업기사",
    "QN:T:9537": "소비자전문상담사1급",
    "NT:기능사:궤도장비정비기능사": "궤도장비정비기능사",
    "NT:기능사:제품응용모델링기능사": "제품응용모델링기능사",
    "NT:기능사:신발제조기능사": "신발제조기능사",
}
ABOLISHED_IN_2027 = {
    "NT:산업기사:포장산업기사": "포장산업기사",
    "NT:기능사:석공예기능사": "석공예기능사",
}
PROFESSIONAL_NO_2027_EXAM = "NP:소방안전교육사"


class Qnet2027NoExamStatusTest(unittest.TestCase):
    def test_official_plan_and_saved_status_agree(self) -> None:
        plan = ROOT / "raw" / "2027_national_technical_exam_plan_full.pdf"
        raw = plan.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(),
                         "3df76662e21b720feca3d73f446e927b4143f276b611b3c7263dc11b03915aa0")
        with fitz.open(stream=raw, filetype="pdf") as document:
            summary = " ".join(document[14].get_text().split())
        for qualification_id, name in EVEN_YEAR_ONLY.items():
            self.assertIn(name, summary)
            source = server.QUALIFICATION_SCHEDULE_SOURCES[qualification_id]
            self.assertEqual(source["status_label"], "2027년 정기시험 미시행")
            self.assertEqual(source["kind"], "official_notice")
            self.assertIn("moel.go.kr", source["url"])
        for qualification_id, name in ABOLISHED_IN_2027.items():
            self.assertIn(name, summary)
            source = server.QUALIFICATION_SCHEDULE_SOURCES[qualification_id]
            self.assertEqual(source["status_label"], "2027년 폐지 예정")
            self.assertIn("moel.go.kr", source["url"])

        professional = server.QUALIFICATION_SCHEDULE_SOURCES[PROFESSIONAL_NO_2027_EXAM]
        self.assertEqual(professional["status_label"], "2027년 미시행")
        self.assertIn("q-net.or.kr", professional["url"])
        self.assertIn("격년 시행", professional["note"])

    def test_official_no_exam_label_does_not_hide_later_live_date(self) -> None:
        identifiers = (*EVEN_YEAR_ONLY, *ABOLISHED_IN_2027,
                       PROFESSIONAL_NO_2027_EXAM)
        self.assertEqual(len(identifiers), 11)
        for qualification_id in identifiers:
            source = server.QUALIFICATION_SCHEDULE_SOURCES[qualification_id]
            self.assertEqual(server.schedule_date_state(
                "empty", False, source, qualification_id=qualification_id),
                "checked_no_date", qualification_id)
            self.assertEqual(server.schedule_date_state(
                "live", True, source, qualification_id=qualification_id),
                "dated", qualification_id)


if __name__ == "__main__":
    unittest.main()
