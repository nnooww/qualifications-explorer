from __future__ import annotations

import sys
import unittest
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
import server


class PrivateOnDemandStatusTests(unittest.TestCase):
    def test_issuer_exam_guidance_keeps_exact_pqi_registration_link(self):
        item = {
            "id": "P:2012-0187", "family": "private",
            "managing_body": "(재)국제평생교육개발원", "website": None,
            "has_schedule": False,
        }
        with closing(server.connect()) as connection:
            server.apply_schedule_lookup(connection, item, None, None)
        lookup = item["schedule_lookup"]
        self.assertEqual(lookup["status"], "unsupported")
        self.assertEqual(lookup["source_kind"], "issuer_home")
        self.assertIn("ilec1004.co.kr", lookup["source_url"])
        self.assertIn("pqi.or.kr", lookup["registration_url"])

    def test_verified_issuers_show_personal_exam_window(self):
        cases = [
            ("한국능력개발진흥원", None, "edupool.co.kr", "온라인 CBT"),
            ("한국엔씨에스자격개발원(주)", None, "ncs.or.kr", "수강률"),
            ("(주)한국자격증협회", None, "korea-kca.com", "출석률"),
            ("주식회사 국민평생교육원", None, "nllc-edu.com", "실습 과제"),
            ("(주)한국교육진흥협회", None, "klsp.co.kr", "수강기간"),
            ("한국교육과정평가협회", None, "kcea.pe.kr", "일부 실기평가"),
            ("(주)한국사이버진흥원", None, "krcls.kr", "온라인 수강"),
            ("한국자격검정평가진흥원", None, "korea-edu.net", "수강 종료일"),
            ("(주)한국직업능력검정협회", None, "kllo.kr", "강의실"),
            ("한국자격검정진흥원", "https://ksap.kr", "ksap.kr", "실기 과제"),
            ("한국자격검정진흥원", "https://nile-edu.net/", "nile-edu.net", "출석률"),
        ]
        with closing(server.connect()) as connection:
            for issuer, website, hostname, expected in cases:
                item = {
                    "id": "P:test", "family": "private", "managing_body": issuer,
                    "website": website, "has_schedule": False,
                }
                server.apply_schedule_lookup(connection, item, None, None)
                lookup = item["schedule_lookup"]
                self.assertEqual(lookup["status"], "unsupported")
                self.assertIn(hostname, lookup["source_url"])
                self.assertEqual(lookup["source_kind"], "on_demand_exam")
                self.assertIn(expected, lookup["reason"])

    def test_course_guides_do_not_claim_a_shared_exam_date(self):
        cases = [
            ("(주)한국검정평가원", "https://www.kied.kr", "issuer_exam_guide", "확인된 노인돌봄생활지원사"),
            ("(주)한국교육검정원", "https://www.kefe.co.kr", "issuer_exam_guide", "확인된 사물인터넷지도사"),
            ("한국교육인증평가원", "https://www.kiae.co.kr", "issuer_course_guide", "한국지식교육협회"),
            ("한국전문지도사협회", "https://k-leader.co.kr", "academic_assessment", "중간, 기말"),
            ("한국평생교육인증원", "https://npkoles.kr/", "course_schedule", "수강반별"),
            ("한국평생교육인증원", "https://www.koles.kr/", "course_schedule", "수강반별"),
            ("KBS미디어 평생교육원", "https://www.kbsedu.co.kr", "issuer_course_guide", "AI비즈니스전문가"),
            ("한국산업인력진흥원(주)", "https://www.ep.co.kr", "issuer_exam_guide", "확인된 독서심리상담사"),
            ("(사)한국문화센터연합회", "http://hanc.co.kr", "course_schedule", "분기 일정"),
            ("(사)한국능률협회", "https://www.kma.or.kr", "issuer_course_guide", "수강기간은 시험일과 다를"),
            ("한국민간자격발급협회", None, "registration_record", "홈페이지가 입력되지"),
            ("한국지식자원개발원", None, "issuer_home", "시험 공고 본문을 확인할 수 없었습니다"),
        ]
        with closing(server.connect()) as connection:
            for issuer, website, kind, expected in cases:
                item = {
                    "id": "P:test", "family": "private", "managing_body": issuer,
                    "website": website, "has_schedule": False,
                }
                server.apply_schedule_lookup(connection, item, None, None)
                lookup = item["schedule_lookup"]
                self.assertEqual(lookup["status"], "unsupported")
                self.assertEqual(lookup["source_kind"], kind)
                self.assertIn(expected, lookup["reason"])
                self.assertIsNone(item["next_exam_start"])


if __name__ == "__main__":
    unittest.main()
