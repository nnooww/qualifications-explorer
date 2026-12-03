"""Audit publicly announced exam modes for five large current PQI issuers.

This records the pages actually inspected. Course dates are never treated as
qualification exam dates, and provider-level guidance is not projected onto
every registered qualification without individual course evidence.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
OUTPUT = ROOT / "audit_large_private_issuer_modes_c_20261125.json"
KST = timezone(timedelta(hours=9))
CHECK_DATE = "20261125"

SOURCES = {
    "k_leader_program": (
        "http://www.k-leader.co.kr/program.html",
        ("기존 방식 그대로의 중간+기말", "별도의 시험검정 없음"),
    ),
    "k_leader_qualification": (
        "http://www.k-leader.co.kr/certi.html",
        ("한국전문지도사협회", "자격정보"),
    ),
    "kiae_home": (
        "http://www.kiae.co.kr/main/main_new.asp",
        ("한국교육인증평가원은 자격증 발급 기관 입니다", "한국지식교육협회"),
    ),
    "goodedu_customer_service_course": (
        "https://www.goodedu.net/lecture/view.asp?c1=41&c2=41016&num=1202",
        ("고객응대서비스전문가 1급", "2021-001985", "한국교육인증평가원",
         "진도율 60% 이상 시 온라인 시험 응시"),
    ),
    "krcls_home": (
        "https://krcls.kr/main/",
        ("온라인으로 강의 수강과 시험 응시가 가능", "시간과 장소에 관계없이"),
    ),
    "krcls_registration": (
        "https://uiryeong.krcls.kr/landing/reg5.asp",
        ("반려조관리사 1급", "2020-001506", "(주)한국사이버진흥원"),
    ),
    "seojeong_private_course_list": (
        "https://www.seojeong.ac.kr/extstud/creditbank/curriculum001.do",
        ("민간자격과정", "천연발효식초제조사 과정"),
    ),
    "seojeong_notice_list": (
        "https://www.seojeong.ac.kr/extstud/notice/notice.do",
        ("2026학년도 파크골프지도자 1급 양성과정", "2026학년도 수채화지도사 양성과정"),
    ),
    "songgok_enrolment": (
        "https://lead.songgok.ac.kr/cont.do?gb=21",
        ("자격증 취득 교육과정 수강생", "각 자격증별 자격관리기관 문의"),
    ),
    "songgok_course_list": (
        "https://lead.songgok.ac.kr/lect.do?gb=31",
        ("전체교육과정", "등록된 과정정보가 없습니다"),
    ),
    "songgok_notice_list": (
        "https://lead.songgok.ac.kr/board.do?S_BOARDID=BO1001&gb=41",
        ("공지사항", "작성자 등록일 조회수"),
    ),
}

SEOJEONG_POSTERS = {
    "parkgolf_grade1": {
        "article_url": "https://www.seojeong.ac.kr/extstud/notice/notice.do?articleNo=18279&mode=view",
        "image_url": "https://www.seojeong.ac.kr/_attach/seojeong/editor-image/2026/10/buqroxNMpUrKnYlTRUQnGgmQSn.png",
        "file": "raw/large_private_c_seojeong_park1_20261125.png",
        "qualification_id": "P:2026-003865", "finding": "교육기간 2026-10-19~11-23. 시험일 표기 없음.",
    },
    "parkgolf_grade2": {
        "article_url": "https://www.seojeong.ac.kr/extstud/notice/notice.do?articleNo=18278&mode=view",
        "image_url": "https://www.seojeong.ac.kr/_attach/seojeong/editor-image/2026/10/YvxBeeqoDQNCNsHDnghTZHHVzy.png",
        "file": "raw/large_private_c_seojeong_park2_20261125.png",
        "qualification_id": "P:2026-003865", "finding": "교육기간 2026-10-24~11-21. 시험일 표기 없음.",
    },
    "urban_sketch": {
        "article_url": "https://www.seojeong.ac.kr/extstud/notice/notice.do?articleNo=18277&mode=view",
        "image_url": "https://www.seojeong.ac.kr/_attach/seojeong/editor-image/2026/10/CMwUqbZUIDWnYwHTdUORNaBFcs.png",
        "file": "raw/large_private_c_seojeong_urban_20261125.png",
        "qualification_id": "P:2026-001386", "finding": "교육기간 2026-10-14~12-30. 시험일 표기 없음.",
    },
    "watercolor": {
        "article_url": "https://www.seojeong.ac.kr/extstud/notice/notice.do?articleNo=18276&mode=view",
        "image_url": "https://www.seojeong.ac.kr/_attach/seojeong/editor-image/2026/10/rmyHxTXvrmRjOgYBYTBNRCldOF.png",
        "file": "raw/large_private_c_seojeong_watercolor_20261125.png",
        "qualification_id": "P:2026-001385", "finding": "교육기간 2026-10-12~12-28. 시험일 표기 없음.",
    },
}

ISSUERS = (
    ("서정대학교", ["seojeong_private_course_list", "seojeong_notice_list"],
     "course_cohort_dates_only", "최근 평생교육원 과정·공지와 포스터 4개는 교육기간을 표시하나 시험일은 표시하지 않음"),
    ("한국전문지도사협회", ["k_leader_program", "k_leader_qualification"],
     "partner_university_curriculum_assessment", "제휴 프로그램은 대학 중간·기말 평가를 사용하며 별도 자격 검정시험이 없다고 안내"),
    ("한국교육인증평가원", ["kiae_home", "goodedu_customer_service_course"],
     "learner_initiated_online_in_verified_course", "평가원이 연결한 교육운영 사이트의 검증된 예시 과정은 수강신청 1주 후·진도율 60% 이상에 개인별 온라인 응시"),
    ("(주)한국사이버진흥원", ["krcls_home", "krcls_registration"],
     "learner_initiated_online", "공식 사이트는 개인이 원하는 시기에 온라인 수강·시험 응시 가능하다고 안내"),
    ("송곡대학교", ["songgok_enrolment", "songgok_course_list", "songgok_notice_list"],
     "course_specific_exam_unpublished", "평생직업교육대학의 공개 과정 목록이 비어 있고 자격시험 일정은 자격관리기관에 문의하도록 안내"),
)


def fetch_source(item: tuple[str, tuple[str, tuple[str, ...]]]) -> tuple[str, dict]:
    source_id, (url, required) = item
    try:
        response = requests.get(url, timeout=25)
        response.raise_for_status()
        raw = response.content
        page = BeautifulSoup(raw, "html.parser")
        extracted = re.sub(r"\s+", " ", page.get_text(" ", strip=True))
        absent = [phrase for phrase in required if phrase not in extracted]
        path = ROOT / "raw" / f"large_private_c_{source_id}_{CHECK_DATE}.html"
        path.write_bytes(raw)
        result = {
            "url": url, "final_url": response.url, "http_status": response.status_code,
            "raw_path": str(path.relative_to(ROOT)).replace("\\", "/"),
            "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw),
            "verified_phrases": [phrase for phrase in required if phrase not in absent],
            "missing_phrases": absent,
            "status": "verified" if not absent else "page_changed_review_needed",
        }
    except requests.RequestException as exc:
        result = {"url": url, "status": "inaccessible", "error": str(exc)[:240]}
    return source_id, result


def main() -> None:
    with ThreadPoolExecutor(max_workers=5) as pool:
        sources = dict(pool.map(fetch_source, SOURCES.items()))
    with sqlite3.connect(DB) as connection:
        connection.row_factory = sqlite3.Row
        names = tuple(issuer[0] for issuer in ISSUERS)
        rows = connection.execute(
            "SELECT id,name,grade,managing_body,registration_number,website "
            "FROM qualification WHERE family='private' AND status='등록완료' "
            "AND managing_body IN (?,?,?,?,?) ORDER BY managing_body,registration_number", names
        ).fetchall()
        future_ids = {row[0] for row in connection.execute(
            "SELECT DISTINCT qualification_id FROM exam_event WHERE qualification_id IS NOT NULL "
            "AND exam_start IS NOT NULL AND COALESCE(exam_end,exam_start)>=?",
            (datetime.now(KST).date().isoformat(),),
        )}
    by_issuer = {}
    for row in rows:
        by_issuer.setdefault(row["managing_body"], []).append(dict(row))
    providers = []
    for issuer, source_ids, observed_mode, scope_note in ISSUERS:
        group = by_issuer.get(issuer, [])
        if not group or any(row["id"] != f"P:{row['registration_number']}" for row in group):
            raise ValueError(f"PQI identity missing or malformed for {issuer}")
        numbers = "\n".join(row["registration_number"] for row in group)
        providers.append({
            "issuer": issuer, "current_registered_qualification_count": len(group),
            "issuer_websites_in_pqi": dict(Counter(row["website"] for row in group)),
            "registration_number_list_sha256": hashlib.sha256(numbers.encode()).hexdigest(),
            "registration_number_examples": [row["registration_number"] for row in group[:5]],
            "saved_future_qualification_count": sum(row["id"] in future_ids for row in group),
            "official_source_ids": source_ids, "observed_mode": observed_mode,
            "scope_note": scope_note,
            "published_shared_fixed_future_exam_date_found_on_checked_sources": False,
            "limitations": "열거한 공개 자료만 확인. 모든 개별 자격·학과·제휴과정의 예외를 전수 확인한 결과는 아님. 교육기간은 시험기간이 아님.",
        })
    exact_samples = []
    for issuer, reg, qualification_name, source_id in [
        ("한국교육인증평가원", "2021-001985", "고객응대서비스전문가", "goodedu_customer_service_course"),
        ("(주)한국사이버진흥원", "2020-001506", "반려조관리사", "krcls_registration"),
    ]:
        matched = next((row for row in by_issuer[issuer]
                        if row["registration_number"] == reg and row["name"] == qualification_name), None)
        if not matched or sources[source_id]["status"] != "verified":
            raise ValueError(f"Official current qualification example mismatch: {issuer} {reg}")
        exact_samples.append({"id": matched["id"], "name": qualification_name,
                              "issuer": issuer, "official_source_id": source_id})
    posters = {}
    for key, spec in SEOJEONG_POSTERS.items():
        data = spec.copy()
        path = ROOT / data["file"]
        raw = path.read_bytes()
        data["sha256"] = hashlib.sha256(raw).hexdigest()
        data["bytes"] = len(raw)
        if not any(row["id"] == data["qualification_id"] for row in by_issuer["서정대학교"]):
            raise ValueError(f"No current PQI record for Seojeong poster {key}")
        posters[key] = data
    result = {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "scope": "Five issuers in current PQI registration catalog; official public qualification examination pages and current university course listings",
        "total_current_registered_qualifications_in_scope": len(rows),
        "sources": sources, "seojeong_poster_images_visually_reviewed": posters,
        "verified_exact_course_identity_examples": exact_samples,
        "providers": providers, "new_future_exam_events_imported": 0,
        "reason_no_import": "확인한 공식 페이지에 이 5개 기관 자격증의 등록번호와 연결되는 정확한 미래 시험일이 발표되지 않음. 개인별 응시와 교육기간을 공통 시험일로 변환하지 않음.",
    }
    OUTPUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"providers": len(providers), "qualifications": len(rows),
                      "verified_pages": sum(s["status"] == "verified" for s in sources.values()),
                      "all_pages": len(sources), "new_events": 0}, ensure_ascii=False))


if __name__ == "__main__":
    main()
