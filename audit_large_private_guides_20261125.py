"""Pin official issuer guides and add carefully scoped schedule-source hints."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import requests
from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
KST = timezone(timedelta(hours=9))
PAGES = [
    {
        "host": "kbsedu.co.kr",
        "issuer": "KBS미디어 평생교육원",
        "official_issuer_text": "KBS미디어평생교육원",
        "url": "https://www.kbselife.com/alliance_korea/",
        "raw": "raw/kbselife_ai_business_course_20261125.html",
        "registration": "2022-000099",
        "qualification": "AI비즈니스전문가",
        "required_text": ["강의 진도율", "시험 응시", "자격증 발급 신청"],
        "source": {
            "url": "https://www.kbselife.com/alliance_korea/",
            "label": "KBS미디어 평생교육원 과정 안내",
            "kind": "issuer_course_guide",
            "note": "이 기관이 공동 운영하는 AI비즈니스전문가 과정은 강의 진도율을 채운 뒤 시험에 응시하도록 안내합니다. 이 페이지에 공통 시험일은 없으며, 다른 자격의 개설과 평가 시점은 각 과정에서 확인해야 합니다."
        },
    },
    {
        "host": "kied.kr",
        "issuer": "(주)한국검정평가원",
        "url": "https://www.kied.kr/lecture/senior-care/senior-care.asp",
        "raw": "raw/kied_senior_care_exam_20261125.html",
        "registration": "2023-005319",
        "qualification": "노인돌봄생활지원사",
        "required_text": ["상시검정", "시험은 언제/어디서 보나요?", "언제든지"],
        "source": {
            "url": "https://www.kied.kr/lecture/senior-care/senior-care.asp",
            "label": "한국검정평가원 과정별 시험 안내",
            "kind": "issuer_exam_guide",
            "note": "이 기관의 확인된 노인돌봄생활지원사 과정은 강의실에서 개인별 상시 시험을 안내합니다. 다른 자격의 개설 여부와 실제 응시 방식은 해당 과정에서 확인해야 합니다."
        },
    },
    {
        "host": "kefe.co.kr",
        "issuer": "(주)한국교육검정원",
        "url": "https://www.kefe.co.kr/sub/c_license/licenseD_10.asp",
        "raw": "raw/kefe_iot_course_exam_20261125.html",
        "registration": "2019-002932",
        "qualification": "사물인터넷지도사",
        "required_text": ["온라인시험 합격 후", "자격증 발급 가능 기간"],
        "source": {
            "url": "https://www.kefe.co.kr/sub/c_license/licenseD_10.asp",
            "label": "한국교육검정원 과정별 시험 안내",
            "kind": "issuer_exam_guide",
            "note": "이 기관의 확인된 사물인터넷지도사 과정은 온라인 시험을 안내하지만 공통 시험일은 게시하지 않았습니다. 다른 자격의 현재 개설과 실제 응시 시점은 각 과정에서 확인해야 합니다."
        },
    },
    {
        "host": "kiae.co.kr",
        "issuer": "한국교육인증평가원",
        "url": "http://kiae.co.kr/main/main_new.asp",
        "raw": "raw/kiae_issuer_course_guide_20261125.html",
        "registration": "2018-005199",
        "qualification": "심리상담사",
        "required_text": ["자격증 수강을 원하실 경우", "한국지식교육협회"],
        "source": {
            "url": "http://kiae.co.kr/main/main_new.asp",
            "label": "한국교육인증평가원 과정 안내",
            "kind": "issuer_course_guide",
            "note": "발급기관 공식 사이트는 수강을 한국지식교육협회 과정으로 안내합니다. 공통 시험일은 이 페이지에 없으며, 해당 자격의 실제 과정과 평가 시점은 수강 경로에서 확인해야 합니다."
        },
    },
    {
        "host": "ep.co.kr",
        "issuer": "한국산업인력진흥원(주)",
        "official_issuer_text": "한국산업인력진흥원",
        "url": "https://www.ep.co.kr/license/license_81.asp",
        "raw": "raw/ep_reading_counselor_exam_20261125.html",
        "registration": "2020-003924",
        "qualification": "독서심리상담사",
        "required_text": ["온라인 시험 합격 후", "자격관리기관", "한국산업인력진흥원"],
        "source": {
            "url": "https://www.ep.co.kr/license/license_81.asp",
            "label": "한국산업인력진흥원 과정별 시험 안내",
            "kind": "issuer_exam_guide",
            "note": "이 기관의 확인된 독서심리상담사 과정은 온라인 강의와 온라인 시험을 안내하지만 공통 시험일은 게시하지 않았습니다. 다른 자격의 운영 과정과 개인별 응시 시점은 과정별로 확인해야 합니다."
        },
    },
]
GENERAL_GUIDES = [
    {
        "host": "k-leader.co.kr", "issuer": "한국전문지도사협회",
        "url": "http://k-leader.co.kr/certi.html",
        "raw": "raw/k_leader_assessment_20261125.html",
        "required_text": ["한국전문지도사협회", "대학 정규 과정", "중간/기말/리포트"],
        "source": {
            "url": "http://k-leader.co.kr/certi.html",
            "label": "한국전문지도사협회 자격 평가 안내",
            "kind": "academic_assessment",
            "note": "협회 공식 자격 안내는 대학 정규과정의 중간, 기말 및 리포트 평가를 설명합니다. 자격마다 실제 운영 과정과 평가일은 달라질 수 있으므로 해당 대학이나 협회의 과정을 확인해야 합니다."
        },
    },
]
COURSE_CALENDARS = [
    {
        "host": "kma.or.kr", "issuer": "(사)한국능률협회",
        "url": "https://www.kma.or.kr/usrs/eduRegMgnt/eduRegMgntForm.do?mkey=36299&p_ctgry_id=527",
        "raw": "raw/kma_qualification_courses_20261125.html",
        "source": {
            "url": "https://www.kma.or.kr/usrs/eduRegMgnt/eduRegMgntForm.do?mkey=36299&p_ctgry_id=527",
            "label": "한국능률협회 자격 교육과정 목록",
            "kind": "issuer_course_guide",
            "note": "협회는 자격별 교육과정과 수강기간을 따로 게시합니다. 수강기간은 시험일과 다를 수 있으므로 해당 자격의 과정 시간표에서 실제 평가일을 확인해야 합니다."
        },
    },
    {
        "host": "npkoles.kr", "issuer": "한국평생교육인증원",
        "url": "https://www.npkoles.kr/sub5_4.asp",
        "raw": "raw/npkoles_exam_2026_20261125.html",
        "source": {
            "url": "https://www.npkoles.kr/sub5_4.asp",
            "label": "한국평생교육인증원 과정별 시험기간",
            "kind": "course_schedule",
            "note": "이 기관은 수강반별 시험기간을 공지합니다. 저장된 다음 날짜가 없는 자격은 이 일정표에 해당 과정이 있는지 확인해야 하며, 실제 응시 대상은 본인의 수강반에 따릅니다."
        },
    },
    {
        "host": "koles.kr", "issuer": "한국평생교육인증원",
        "url": "https://www.koles.kr/sub5_4.asp",
        "raw": "raw/koles_exam_2026_20261125.html",
        "source": {
            "url": "https://www.koles.kr/sub5_4.asp",
            "label": "한국평생교육인증원 과정별 시험기간",
            "kind": "course_schedule",
            "note": "이 기관은 수강반별 시험기간을 공지합니다. 저장된 다음 날짜가 없는 자격은 이 일정표에 해당 과정이 있는지 확인해야 하며, 실제 응시 대상은 본인의 수강반에 따릅니다."
        },
    },
    {
        "host": "hanc.co.kr", "issuer": "(사)한국문화센터연합회",
        "url": "http://hanc.co.kr/service/bbs/board.php?bo_table=c_notice&wr_id=63",
        "raw": "raw/hanc_2026_q4_notice_20261125.html",
        "source": {
            "url": "http://hanc.co.kr/service/bbs/board.php?bo_table=c_notice&wr_id=63",
            "label": "한국문화센터연합회 분기 시험일정",
            "kind": "course_schedule",
            "note": "협회 공식 분기 일정은 공예 분야별 시험일을 게시합니다. 이 자격의 정확한 다음 일정과 응시 등급이 표에 있는지는 공식 공고 및 협회에서 확인해야 합니다."
        },
    },
]


def active_count(connection: sqlite3.Connection, issuer: str, host: str) -> int:
    websites = connection.execute(
        "SELECT website FROM qualification WHERE family='private' AND status='등록완료' "
        "AND managing_body=?", (issuer,)
    )
    return sum((urlsplit(website or "").hostname or "").removeprefix("www.") == host
               for (website,) in websites)


def main() -> None:
    with sqlite3.connect(ROOT / "catalog.sqlite3") as connection:
        evidence = []
        for spec in PAGES:
            response = requests.get(spec["url"], timeout=20)
            response.raise_for_status()
            response.encoding = response.apparent_encoding
            content = response.content
            text = BeautifulSoup(response.text, "html.parser").get_text(" ", strip=True)
            expected = [spec["registration"], spec["qualification"],
                        spec.get("official_issuer_text", spec["issuer"]),
                        *spec["required_text"]]
            if not all(value in text for value in expected):
                raise ValueError(f"Official identity or exam method changed: {spec['url']}")
            registration = connection.execute(
                "SELECT id FROM qualification WHERE id=? AND managing_body=? AND status='등록완료'",
                ("P:" + spec["registration"], spec["issuer"]),
            ).fetchone()
            if not registration:
                raise ValueError(f"Current PQI identity mismatch: {spec['registration']}")
            raw = ROOT / spec["raw"]
            raw.parent.mkdir(exist_ok=True)
            raw.write_bytes(content)
            evidence.append({
                "issuer": spec["issuer"], "host": spec["host"],
                "current_pqi_registrations_on_host": active_count(connection, spec["issuer"], spec["host"]),
                "verified_course_registration": spec["registration"],
                "official_url": spec["url"], "raw_path": spec["raw"],
                "sha256": hashlib.sha256(content).hexdigest(),
                "scope_limit": "One course proves its own method, not every current PQI registration on this host.",
            })
        for spec in COURSE_CALENDARS:
            raw = ROOT / spec["raw"]
            if not raw.exists():
                raise FileNotFoundError(raw)
            evidence.append({
                "issuer": spec["issuer"], "host": spec["host"],
                "current_pqi_registrations_on_host": active_count(connection, spec["issuer"], spec["host"]),
                "official_url": spec["url"], "raw_path": spec["raw"],
                "sha256": hashlib.sha256(raw.read_bytes()).hexdigest(),
                "scope_limit": "Calendar contains course-specific cohorts, not a single exam for every registered qualification.",
            })
        for spec in GENERAL_GUIDES:
            response = requests.get(spec["url"], timeout=20)
            response.raise_for_status()
            response.encoding = response.apparent_encoding
            content = response.content
            text = BeautifulSoup(response.text, "html.parser").get_text(" ", strip=True)
            if not all(value in text for value in spec["required_text"]):
                raise ValueError(f"Official assessment guide changed: {spec['url']}")
            raw = ROOT / spec["raw"]
            raw.write_bytes(content)
            evidence.append({
                "issuer": spec["issuer"], "host": spec["host"],
                "current_pqi_registrations_on_host": active_count(connection, spec["issuer"], spec["host"]),
                "official_url": spec["url"], "raw_path": spec["raw"],
                "sha256": hashlib.sha256(content).hexdigest(),
                "scope_limit": "Issuer-level academic method; individual PQI qualifications were not all checked.",
            })
    source_file = ROOT / "non_qnet_schedule_sources.json"
    sources = json.loads(source_file.read_text(encoding="utf-8"))
    by_host = sources.setdefault("by_private_website", {})
    for spec in [*PAGES, *COURSE_CALENDARS, *GENERAL_GUIDES]:
        if spec["host"] in by_host and by_host[spec["host"]] != spec["source"]:
            raise ValueError(f"Existing host mapping differs: {spec['host']}")
        by_host[spec["host"]] = spec["source"]
    source_file.write_text(json.dumps(sources, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    audit = {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "scope": "Official issuer course guides and existing course calendars; not an audit of every registered course",
        "current_registrations_with_a_source_hint": sum(row["current_pqi_registrations_on_host"] for row in evidence),
        "entries": evidence,
    }
    target = ROOT / "audit_large_private_guides_20261125.json"
    target.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in audit.items() if key != "entries"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
