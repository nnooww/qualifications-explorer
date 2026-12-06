"""Read-only audit of ten nationally classified qualifications with no future exam event."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
AUDIT = ROOT / "audit_sixth_ten_national_public_2027_recheck_20261206_agent.json"
RAW_DIR = ROOT / "raw" / "sixth_ten_national_public_2027_recheck_20261206_agent"
SOURCES = {
    "road_traffic_instructor_exam_guide": "https://www.safedriving.or.kr/itGuide/selectItGuide01.do?menuCd=MN-PO-1411",
    "tour_conductor_acquisition_steps": "https://tchrm.or.kr/certificate/info/procedure",
    "urban_farming_qualification_law": "https://law.go.kr/LSW/lsLinkCommonInfo.do?chrClsCd=010202&lsJoLnkSeq=1004170073",
    "childcare_qualification_grade_rules": "https://chrd.childcare.go.kr/ctis/content/tch_kind_01_0.jsp",
    "librarian_qualification_law": "https://www.law.go.kr/lsLinkCommonInfo.do?chrClsCd=010202&lsJoLnkSeq=1031837093",
    "funeral_director_qualification_law": "https://law.go.kr/LSW/lsLinkCommonInfo.do?chrClsCd=010202&lsJoLnkSeq=1032584469",
    "mental_health_specialist_certification": "https://www.ncmh.go.kr/ncmh/board/openDataPoplView.do?board_id=ncmh_OPEN_BOARD_DATA&menu_cd=07_02&no=166",
    "school_social_worker_qualification_law": "https://www.law.go.kr/lsLinkCommonInfo.do?chrClsCd=010202&lsJoLnkSeq=1029732611",
}
TARGETS = (
    ("NP:자동차운전전문학원강사", "road_traffic_instructor_exam_guide", "2027_round_not_announced_in_reviewed_official_sources", "일정 공개 안됨",
     "한국도로교통공단은 강사 자격시험 합격 후 연수교육 수료를 요구하며 시험일정은 당해 연도 초 공고한다고 안내한다. 2027 확정 공고는 현재 안내와 2027 공식 검색에서 찾지 못했다. 2026 연수교육 날짜는 시험일이 아니다."),
    ("NP:자동차운전전문학원기능검정원", "road_traffic_instructor_exam_guide", "2027_round_not_announced_in_reviewed_official_sources", "일정 공개 안됨",
     "한국도로교통공단의 동일 안내에서 기능검정원도 자격시험 합격과 연수교육 수료를 구분한다. 2027 확정 시험 공고는 현재 안내와 2027 공식 검색에서 찾지 못했다. 강사 시험 단계나 연수교육을 기능검정원 시험에 복사하지 않는다."),
    ("NP:국외여행인솔자", "tour_conductor_acquisition_steps", "qualification_by_training_or_experience_no_common_exam", "공통 시험일 없음",
     "한국여행업협회 자격 취득절차는 요건 확인, 소양·양성교육, 자격증 신청으로 이루어진다. 관광통역안내사 소지자는 별도 교육 없이 신청 가능하다. 교육기관별 개강일을 공통 자격시험일로 수입하지 않는다."),
    ("NP:도시농업관리사", "urban_farming_qualification_law", "existing_technical_credential_plus_training_no_common_exam", "공통 시험일 없음",
     "도시농업법 제11조의2는 관련 국가기술자격 보유와 지정 전문인력 양성과정 이수를 함께 요구한다. 원예기능사 같은 선행 자격시험의 날짜를 도시농업관리사 시험으로 오인하지 않는다."),
    ("NP:보육교사", "childcare_qualification_grade_rules", "education_experience_review_no_common_exam", "공통 시험일 없음",
     "현행 보육교직원 통합정보의 1·2·3급 요건은 학위·교과목·실습 또는 경력·승급교육·양성교육과 자격서류 심사다. 대학 졸업시험과 승급교육 날짜는 공통 보육교사 국가시험일이 아니다."),
    ("NP:사서", "librarian_qualification_law", "education_experience_review_no_common_exam", "공통 시험일 없음",
     "2026년 현행 도서관법 제43조는 도서관·문헌정보 학력 및 경력을 갖춘 사람에게 사서자격증을 발급하도록 한다. 사서직 공무원 채용시험은 자격증 취득 시험이 아니므로 수입하지 않는다."),
    ("NP:장례지도사", "funeral_director_qualification_law", "education_and_no_exam_review", "공통 시험일 없음",
     "장사법 제29조의2는 교육기관의 교육과정 수료 후 시·도지사가 무시험 검정·교부한다고 명시한다. 기관별 교육 수료일은 공통 시험일이 아니다."),
    ("NP:정신건강사회복지사", "mental_health_specialist_certification", "supervised_training_no_common_exam", "공통 시험일 없음",
     "국립정신건강센터는 지정 수련기관 1년 또는 3년 이상 수련이나 2급 취득 후 5년 이상의 경력과 발급 신청을 안내한다. 사회복지사 1급 국가시험은 별도 자격이며 이를 옮기지 않는다."),
    ("NP:정신건강임상심리사", "mental_health_specialist_certification", "supervised_training_no_common_exam", "공통 시험일 없음",
     "국립정신건강센터 정신건강전문요원 자격 신청절차는 수련과 경력·구비서류 검토다. Q-Net 임상심리사나 민간 임상심리전문가 시험일은 별도 자격이므로 이 ID에 넣지 않는다."),
    ("NP:학교사회복지사", "school_social_worker_qualification_law", "social_worker_grade_one_plus_training_no_common_exam", "공통 시험일 없음",
     "사회복지사업법 제11조제3항은 사회복지사 1급 국가시험과 학교사회복지사의 지정기관 수련을 분리한다. 1급 시험일을 학교사회복지사 자격의 공통 시험일로 중복 수입하지 않는다."),
)


def snapshot(item: tuple[str, str]) -> dict:
    key, url = item
    try:
        response = requests.get(url, timeout=35, headers={"User-Agent": "Mozilla/5.0"})
        data = response.content
        RAW_DIR.mkdir(parents=True, exist_ok=True)
        path = RAW_DIR / f"{key}.html"
        path.write_bytes(data)
        page = " ".join(BeautifulSoup(data, "html.parser").stripped_strings)
        if response.status_code >= 400:
            access = "http_error"
        elif any(x in page[:1500] for x in ("방문자 확인", "Access Denied", "서비스 접속이 차단", "비정상 접근")):
            access = "blocked"
        elif len(page) < 150:
            access = "empty_or_javascript_shell"
        else:
            access = "retrieved"
        return {"key": key, "url": url, "raw_path": path.relative_to(ROOT).as_posix(),
                "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data),
                "http_status": response.status_code, "access": access,
                "contains_2027_text_anywhere": "2027" in page}
    except requests.RequestException as exc:
        return {"key": key, "url": url, "access": "fetch_error", "error": str(exc)}


def capture() -> None:
    with ThreadPoolExecutor(max_workers=4) as pool:
        snapshots = list(pool.map(snapshot, SOURCES.items()))
    with closing(sqlite3.connect(f"file:{ROOT / 'catalog.sqlite3'}?mode=ro", uri=True)) as db:
        targets = []
        for qid, key, status, ui_status, note in TARGETS:
            row = db.execute(
                "SELECT q.name,q.grade,q.family,q.managing_body,COUNT(e.id),"
                "SUM(CASE WHEN COALESCE(e.exam_end,e.exam_start)>='2026-12-06' THEN 1 ELSE 0 END) "
                "FROM qualification q LEFT JOIN exam_event e ON e.qualification_id=q.id "
                "WHERE q.id=? GROUP BY q.id", (qid,),
            ).fetchone()
            assert row is not None, qid
            assert row[2] == "national_professional" and row[5] == 0, (qid, row)
            targets.append({"qualification_id": qid, "name": row[0], "grade": row[1],
                            "family": row[2], "managing_body_at_audit": row[3],
                            "saved_events": row[4], "future_or_ongoing_event_windows": row[5],
                            "main_source_snapshot": key, "future_exam_date_status": status,
                            "recommended_ui_status": ui_status, "evidence_and_scope": note,
                            "cumulative_unique_acquirer_threshold": "No date imported; not needed for this audit."})
    audit = {
        "captured_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "as_of_date": "2026-12-06",
        "decision": "No new future exam events: two certifying examinations have no 2027 official dates in the reviewed source scope; eight qualifications use training, credential, or experience review instead of a common national examination.",
        "official_search_scope": [
            "site:koroad.or.kr 2027년 강사 기능검정원 자격시험",
            "site:safedriving.or.kr 2027 강사 기능검정원",
            "site:koroad.or.kr 2027년도 전문학원 자격시험",
            "site:tchrm.or.kr 2027 국외여행인솔자 자격시험",
        ],
        "source_snapshots": snapshots,
        "targets": targets,
        "no_importer_reason": "There is no qualifying exact future exam date to insert. Training schedules and related exams are not matches.",
    }
    AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    verify()


def verify() -> None:
    audit = json.loads(AUDIT.read_text(encoding="utf-8"))
    assert len(audit["targets"]) == 10 and len(audit["source_snapshots"]) == 8
    assert len({x["qualification_id"] for x in audit["targets"]}) == 10
    for source in audit["source_snapshots"]:
        assert source["access"] == "retrieved", source
        data = (ROOT / source["raw_path"]).read_bytes()
        assert len(data) == source["bytes"] and hashlib.sha256(data).hexdigest() == source["sha256"]
        text = " ".join(BeautifulSoup(data, "html.parser").stripped_strings)
        anchors = {
            "road_traffic_instructor_exam_guide": ("기능검정원", "당해 연도 초에 시험일정 공고"),
            "tour_conductor_acquisition_steps": ("교육이수", "자격증 신청"),
            "urban_farming_qualification_law": ("제11조의2", "전문과정을 이수"),
            "childcare_qualification_grade_rules": ("보육교사 1급", "보육교사 2급", "보육교사 3급"),
            "librarian_qualification_law": ("제43조", "학력 및 경력"),
            "funeral_director_qualification_law": ("제29조의2", "무시험검정"),
            "mental_health_specialist_certification": ("수련기관", "자격증 발급 신청"),
            "school_social_worker_qualification_law": ("학교사회복지사", "수련"),
        }
        for phrase in anchors[source["key"]]:
            assert phrase in text, (source["key"], phrase)


if __name__ == "__main__":
    if sys.argv[1:] == ["--verify"]:
        verify()
        print("Verified 10 exact IDs and 8 official source hashes")
    elif len(sys.argv) == 1:
        capture()
        print("Audited 10 qualifications; no importable future event")
    else:
        raise SystemExit("Usage: python audit_sixth_ten_national_public_2027_recheck_20261206_agent.py [--verify]")
