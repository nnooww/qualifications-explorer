"""Record official 2027 schedule checks without altering the shared catalog.

This audit deliberately does not create exam events for individual reservation,
credential issuance, or education dates. Run with --verify to check the saved
source bytes and current read-only qualification mappings.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
RAW_DIR = ROOT / "raw" / "next_ten_national_public_2027_recheck_20261206_agent"
AUDIT = ROOT / "audit_next_ten_national_public_2027_recheck_20261206_agent.json"
SOURCES = {
    "arte_qualification": "https://arte.or.kr/business/professionalTraining/history/intro/index.do",
    "arte_notices": "https://arte.or.kr/information/notice/Notice_BoardList.do",
    "nile_notices": "https://lledu.nile.or.kr/open/notice",
    "nile_reissue": "https://lledu.nile.or.kr/open/notice/4625",
    "ts_bus": "https://main.kotsa.or.kr/portal/contents.do?menuCode=01050200",
    "ts_taxi": "https://main.kotsa.or.kr/portal/contents.do?menuCode=01050400",
    "ts_freight": "https://main.kotsa.or.kr/portal/contents.do?menuCode=01050300",
    "ts_booking": "https://lic.kotsa.or.kr/",
    "koroad_schedule": "https://www.safedriving.or.kr/drvLicnsExam/selectDrvLicnsExamSchedule.do?menuCd=MN-PO-1131",
    "kodia_notices": "https://datatrade.kodia.kr/board/boardList.do?boardTy=1",
    "bcdm_exam_notices": "https://www.bcdm.or.kr/examinfo/announce.asp",
    "bcdm_2027_standard": "https://www.bcdm.or.kr/community/notice.asp?Ls_Cate=&Ls_Mode=view&Ls_Page=1&Ls_UniqNum=20260907235950",
    "nfa_home": "https://nfa.go.kr/nfa/",
    "nfa_notices": "https://nfa.go.kr/nfa/news/notice/",
    "nfa_search": "https://nfa.go.kr/nfa/news/notice/?searchCondition=all&searchKeyword=%ED%99%94%EC%9E%AC%EC%A1%B0%EC%82%AC%EA%B4%80",
    "socinet_home": "https://www.socinet.go.kr/soci/main/main.jsp?MENU_TYPE=S_TOP_SY",
    "kiip_notices": "https://www.kiiptest.org/service/notice?field=all&page=1",
}

TARGETS = (
    (
        "NP:문화예술교육사", "arte_notices", "no_common_exam_and_2027_issuance_unconfirmed",
        "한국문화예술교육진흥원은 2급 자격교부와 교육과정 심사를 운영합니다. 2026년 자격교부 공고는 시험 공고가 아니며, 공식 공지 목록에서 2027년 자격교부 회차도 확인되지 않았습니다. 기관은 누적 취득자 38,660명을 직접 명시합니다.",
    ),
    (
        "NP:평생교육사", "nile_notices", "no_common_exam_and_2027_new_issue_unconfirmed",
        "국가평생교육진흥원의 2027년 재발급·전환발급 계획은 기존 자격증 발급 절차입니다. 신규 발급은 교육과정 이수 후 신청이며 공통 시험일이 아닙니다. 확인한 공식 목록에는 2027년 신규 발급 공고가 없습니다.",
    ),
    (
        "NP:버스운전자격", "ts_bus", "rolling_booking_no_single_national_date",
        "한국교통안전공단은 날짜 확인을 TS국가자격시험 통합홈페이지로 안내합니다. 시험장·좌석 예약형이므로 단일 전국 시험일을 만들 수 없습니다. 예약 화면은 수집 도구에서 접근되지 않았습니다.",
    ),
    (
        "NP:택시운전자격", "ts_taxi", "rolling_booking_no_single_national_date",
        "한국교통안전공단은 날짜 확인을 TS국가자격시험 통합홈페이지로 안내합니다. 시험장·좌석 예약형이므로 단일 전국 시험일을 만들 수 없습니다. 예약 화면은 수집 도구에서 접근되지 않았습니다.",
    ),
    (
        "NP:화물운송종사자격", "ts_freight", "rolling_booking_no_single_national_date",
        "한국교통안전공단은 날짜 확인을 TS국가자격시험 통합홈페이지로 안내합니다. 시험장·좌석 예약형이므로 단일 전국 시험일을 만들 수 없습니다. 예약 화면은 수집 도구에서 접근되지 않았습니다.",
    ),
    (
        "NP:자동차운전면허", "koroad_schedule", "rolling_booking_no_single_national_date",
        "한국도로교통공단 일정 조회는 신청 종류, 면허 종류, 시험장, 날짜를 순서대로 고르는 예약형입니다. 모든 면허와 시험장을 하나의 시험일로 합치지 않습니다.",
    ),
    (
        "NP:데이터거래사", "kodia_notices", "no_common_exam_and_2027_education_unconfirmed",
        "한국데이터산업협회 공지 목록의 최신 내용은 2026년 교육 및 2026-12-04 행사입니다. 2027년 교육 공고가 보이지 않으며 교육일은 공통 시험일이 아닙니다.",
    ),
    (
        "NP:기업재난관리사", "bcdm_exam_notices", "checked_no_published_2027_exam_date",
        "기업재해경감협회 공식 시험공고 최신 목록은 2026년 제51회 실무와 제19회 인증 등입니다. 2027년 개정 기준·명칭 전환 예고는 있지만 시험 접수·시행·발표 날짜는 없습니다. 새 계획관리분야를 이전 실무·대행분야와 동일 회차로 취급하지 않습니다.",
    ),
    (
        "NP:화재조사관", "nfa_search", "checked_no_published_2027_exam_date",
        "소방청 공지사항의 화재조사관 검색 결과를 확인했습니다. 2026년 제21회 공고 뒤에 2027년 제22회 시행일 공고는 표시되지 않습니다. 일부 웹 도구에서는 방문자 확인이 나오지만 원본 검색 응답은 별도로 저장했습니다.",
    ),
    (
        "PUBLIC:kiip-permanent", "socinet_home", "not_confirmed_due_access",
        "법무부 사회통합정보망의 현재 신청가능 평가에는 영주용 종합평가가 없습니다. 한국이민재단 평가 공지 목록은 직접 접근되지 않아 2027 연간계획이 미공개라고 단정할 수 없습니다. 중간평가 2026-12-19는 별도 시험입니다.",
    ),
)


def fetch(item: tuple[str, str]) -> dict:
    name, url = item
    try:
        response = requests.get(url, timeout=30)
        raw = response.content
        RAW_DIR.mkdir(parents=True, exist_ok=True)
        path = RAW_DIR / f"{name}.html"
        path.write_bytes(raw)
        text = " ".join(
            BeautifulSoup(raw.decode("utf-8", errors="replace"), "html.parser").stripped_strings
        )
        blocked_markers = ("방문자 확인", "Web Page Blocked", "Access Denied", "Just a moment", "임시 운영하는 화면입니다")
        access = "blocked" if any(marker in text[:1000] for marker in blocked_markers) else "retrieved"
        if response.status_code >= 400:
            access = "http_error"
        return {
            "name": name,
            "url": url,
            "raw_path": path.relative_to(ROOT).as_posix(),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "bytes": len(raw),
            "http_status": response.status_code,
            "access": access,
            "has_2027_text_anywhere": "2027" in text,
            "has_2026_text_anywhere": "2026" in text,
        }
    except requests.RequestException as exc:
        return {"name": name, "url": url, "access": "fetch_error", "error": str(exc)}


def connect_catalog() -> sqlite3.Connection:
    return sqlite3.connect(f"file:{ROOT / 'catalog.sqlite3'}?mode=ro", uri=True)


def current_qualification(identifier: str, conn: sqlite3.Connection) -> dict:
    row = conn.execute(
        "SELECT q.name, q.family, q.managing_body, COUNT(e.id), "
        "SUM(CASE WHEN e.exam_start >= '2026-12-06' THEN 1 ELSE 0 END) "
        "FROM qualification q LEFT JOIN exam_event e ON e.qualification_id=q.id "
        "WHERE q.id=? GROUP BY q.id", (identifier,)
    ).fetchone()
    assert row is not None, identifier
    assert row[4] == 0, f"future event already saved for {identifier}"
    return {
        "qualification_id": identifier,
        "qualification_name": row[0],
        "family": row[1],
        "managing_body": row[2],
        "saved_events": row[3],
        "future_events": row[4],
    }


def capture() -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=5) as pool:
        snapshots = list(pool.map(fetch, SOURCES.items()))
    conn = connect_catalog()
    qualifications = []
    for identifier, source_name, status, evidence in TARGETS:
        info = current_qualification(identifier, conn)
        info.update({
            "source_snapshot": source_name,
            "2027_exam_date_status": status,
            "evidence_and_scope": evidence,
        })
        qualifications.append(info)
    conn.close()
    audit = {
        "checked_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "scope": "Ten additional national-professional or public qualifications with zero future events on 2026-12-06",
        "official_snapshots": snapshots,
        "qualifications": qualifications,
        "acquirer_threshold": {
            "NP:문화예술교육사": {
                "official_cumulative_count": 38660,
                "source_snapshot": "arte_qualification",
                "note": "Issuer states cumulative recipients directly; none of the dates examined are a common examination.",
            },
            "other_targets": "Not evaluated for new import because no exact common future exam date was verified.",
        },
        "new_verified_2027_exam_dates": [],
        "database_written": False,
        "note": "No importer: qualification-issuance, training and per-seat reservation are not one common exam event. Access-limited sources remain unconfirmed, not unpublished.",
    }
    AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"qualifications": len(qualifications), "snapshots": len(snapshots), "access": {x["name"]: x["access"] for x in snapshots}}, ensure_ascii=False))


def verify() -> None:
    audit = json.loads(AUDIT.read_text(encoding="utf-8"))
    assert len(audit["qualifications"]) == 10
    assert len({row["qualification_id"] for row in audit["qualifications"]}) == 10
    assert audit["database_written"] is False
    assert audit["new_verified_2027_exam_dates"] == []
    conn = connect_catalog()
    for row in audit["qualifications"]:
        current_qualification(row["qualification_id"], conn)
    conn.close()
    for snapshot in audit["official_snapshots"]:
        if "raw_path" in snapshot:
            raw = (ROOT / snapshot["raw_path"]).read_bytes()
            assert hashlib.sha256(raw).hexdigest() == snapshot["sha256"]
            assert len(raw) == snapshot["bytes"]
    print(json.dumps({"verified": True, "audit": AUDIT.name}, ensure_ascii=False))


if __name__ == "__main__":
    verify() if "--verify" in sys.argv else capture()
