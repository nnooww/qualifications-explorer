"""Pin official issuer evidence for five large current PQI issuers.

The audit describes only the pages inspected. Enrollment dates and personal
online test windows are not saved as a shared qualification exam date.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
RAW = ROOT / "raw"
AUDIT = ROOT / "audit_top5_private_issuers_20261125.json"


SOURCES = {
    "kied_course": "https://www.kied.kr/lecture/senior-education/silver-gymnastics-instructor.asp",
    "kied_schedule": "https://www.kied.kr/sub/c_notice/notice_08.asp",
    "klsp_faq": "https://www.klsp.co.kr/faq",
    "klsp_schedule": "https://www.klsp.co.kr/schedule",
    "klsp_class_notice": "https://www.klsp.co.kr/sub.html?r_page=board_view.html&b=schedule&no=419",
    "klsp_class_image": "https://www.klsp.co.kr/pack/naver_editor/upload/PCF6C3919C2611190736.jpg",
    "klsp_barista": "https://www.klsp.co.kr/course?catecode=70",
    "klsp_mismatched_course": "https://www.klsp.co.kr/course?catecode=280",
    "kefe_course": "https://www.kefe.co.kr/sub/c_license/license1_01.asp",
    "kefe_schedule": "https://www.kefe.co.kr/sub/c_notice/notice_08.asp",
    "kefe_faq": "https://www.kefe.co.kr/sub/c_notice/notice_02.asp",
    "kcea_faq": "https://www.kcea.pe.kr/community/faq.asp?m1=88&m2=498&no=2",
    "kcea_park_golf": "https://www.kcea.pe.kr/lecture/view.asp?c1=01&c2=01022&num=149",
    "pqi_band_sample": "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=33872",
    "band_page": "https://band.us/band/48661291",
}


def text_of(data: bytes) -> str:
    soup = BeautifulSoup(data, "html.parser")
    for element in soup(["script", "style"]):
        element.decompose()
    return soup.get_text(" ", strip=True)


def get_source(session: requests.Session, name: str, url: str) -> dict:
    response = session.get(url, timeout=25)
    response.raise_for_status()
    data = response.content
    suffix = ".jpg" if name == "klsp_class_image" else ".html"
    path = RAW / f"top5_{name}_20261125{suffix}"
    path.write_bytes(data)
    return {
        "url": url,
        "final_url": response.url,
        "http_status": response.status_code,
        "raw_path": str(path.relative_to(ROOT)).replace("\\", "/"),
        "sha256": hashlib.sha256(data).hexdigest(),
        "text": "" if suffix == ".jpg" else text_of(data),
    }


def public_source(record: dict) -> dict:
    return {key: value for key, value in record.items() if key != "text"}


def assert_text(source: dict, *fragments: str) -> None:
    for fragment in fragments:
        if fragment not in source["text"]:
            raise ValueError(f"Official source {source['url']} missing {fragment!r}")


def qualifier(connection: sqlite3.Connection, issuer: str, qualification_id: str, number: str, name: str) -> dict:
    rows = connection.execute(
        "SELECT id,name,registration_number,managing_body,status,website "
        "FROM qualification WHERE id=?",
        (qualification_id,),
    ).fetchall()
    if len(rows) != 1:
        raise ValueError(f"No unique catalog entry for {qualification_id}")
    row = dict(rows[0])
    expected = (name, number, issuer, "등록완료")
    got = (row["name"], row["registration_number"], row["managing_body"], row["status"])
    if got != expected:
        raise ValueError(f"Qualification mismatch for {qualification_id}: {got!r}")
    return row


def main() -> None:
    RAW.mkdir(exist_ok=True)
    session = requests.Session()
    session.headers["User-Agent"] = "Mozilla/5.0 (compatible; QualificationsSourceAudit/1.0)"
    sources = {name: get_source(session, name, url) for name, url in SOURCES.items()}
    connection = sqlite3.connect(DB)
    connection.row_factory = sqlite3.Row

    providers = [
        {
            "issuer": "(주)한국검정평가원",
            "sample": qualifier(connection, "(주)한국검정평가원", "P:2026-004821", "2026-004821", "실버체조지도사"),
            "status": "candidate_initiated_online_exam",
            "source_keys": ["kied_course", "kied_schedule"],
            "evidence": "Exact-registration course page says 상시검정 and FAQ says candidates use 시험응시 in 나의강의실 on PC/mobile whenever ready. The checked schedule board has no dated exam entries.",
            "limit": "Other registrations under this issuer were not individually checked; the schedule board's empty rendering does not prove no separate announcements exist.",
        },
        {
            "issuer": "(주)한국교육진흥협회",
            "sample": qualifier(connection, "(주)한국교육진흥협회", "P:2018-000052", "2018-000052", "바리스타"),
            "status": "candidate_initiated_online_exam",
            "source_keys": ["klsp_faq", "klsp_schedule", "klsp_class_notice", "klsp_class_image", "klsp_barista", "klsp_mismatched_course"],
            "evidence": "FAQ says candidates take the online test at a convenient time after enrolling and until one week after their 42-day learning period. The 2026-11-02 notice image says 상시개강 (rolling class opening), not a common exam date.",
            "limit": "An unrelated course page for 스마트폰중독예방지도사 displays registration 2026-003415, while the local PQI record for this issuer/name is 2026-003315. That page was excluded from identity proof. The barista page matches exactly.",
        },
        {
            "issuer": "(주)한국교육검정원",
            "sample": qualifier(connection, "(주)한국교육검정원", "P:2017-005487", "2017-005487", "심리상담사"),
            "status": "online_exam_timing_unverified",
            "source_keys": ["kefe_course", "kefe_schedule", "kefe_faq"],
            "evidence": "Exact-registration course page says qualification issuance follows an online exam. The checked schedule and FAQ board render without dated posts.",
            "limit": "The inspected pages do not establish when an applicant can start the online exam or whether another channel announces fixed dates. No exam date was inferred.",
        },
        {
            "issuer": "한국교육과정평가협회",
            "sample": qualifier(connection, "한국교육과정평가협회", "P:2026-004796", "2026-004796", "파크골프지도자"),
            "status": "candidate_initiated_online_exam",
            "source_keys": ["kcea_faq", "kcea_park_golf"],
            "evidence": "Exact-registration park-golf page says a four-week online course with online exam. FAQ says after enrollment candidates may start an online exam regardless of progress via their class page.",
            "limit": "FAQ names 색종이접기지도사 as a practical-assessment exception. It was not assigned the standard online theory mode; other registrations were not individually checked.",
        },
        {
            "issuer": "한국자격관리평가원",
            "sample": qualifier(connection, "한국자격관리평가원", "P:2016-001689", "2016-001689", "화장품전문가"),
            "status": "issuer_schedule_inaccessible",
            "source_keys": ["pqi_band_sample", "band_page"],
            "evidence": "PQI official detail matches issuer, registration number, and the BAND URL; its 검정시행일정 cell is empty. The public BAND page returned only a JavaScript Loading screen without exam posts.",
            "limit": "No claim about actual exam mode or absence of future dates can be made from the inaccessible BAND content.",
        },
    ]

    required = {
        "kied_course": ("실버체조지도사", "2026-004821", "상시검정", "시험은 언제/어디서 보나요?"),
        "klsp_faq": ("온라인시험", "편하신 시간대", "42일"),
        "klsp_barista": ("바리스타", "2018-000052"),
        "klsp_mismatched_course": ("스마트폰중독예방지도사", "2026-003415"),
        "klsp_class_notice": ("11월 개강반 모집 안내",),
        "kefe_course": ("심리상담사", "2017-005487", "온라인시험"),
        "kcea_faq": ("본원의 시험은 모두 온라인 시험", "색종이접기지도사"),
        "kcea_park_golf": ("파크골프지도자", "2026-004796"),
        "pqi_band_sample": ("화장품전문가", "2016-001689", "band.us/band/48661291"),
        "band_page": ("Loading...",),
    }
    for key, fragments in required.items():
        assert_text(sources[key], *fragments)

    for provider in providers:
        issuer = provider["issuer"]
        statuses = {
            row["status"]: row["n"]
            for row in connection.execute(
                "SELECT status,COUNT(*) AS n FROM qualification "
                "WHERE family='private' AND managing_body=? GROUP BY status",
                (issuer,),
            )
        }
        provider["current_registered_in_local_catalog"] = statuses.get("등록완료", 0)
        provider["other_catalog_status_counts"] = {k: v for k, v in statuses.items() if k != "등록완료"}
        provider["official_sources"] = [public_source(sources[key]) for key in provider.pop("source_keys")]
        provider["fixed_future_exam_date_found_on_checked_pages"] = False

    output = {
        "checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "scope": "Five large issuers from the current PQI private catalog; issuer-level and exact-registration sample-page checks, not an individual audit of every registration",
        "providers_checked": len(providers),
        "current_registered_qualifications_in_scope": sum(p["current_registered_in_local_catalog"] for p in providers),
        "new_future_exam_events_imported": 0,
        "reason_no_new_events": "No exact future shared qualification exam date was published on the inspected pages; online enrollment or candidate-specific windows are not shared exam-event dates.",
        "providers": providers,
    }
    AUDIT.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"providers": len(providers), "registrations": output["current_registered_qualifications_in_scope"], "new_events": 0, "audit": str(AUDIT)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
