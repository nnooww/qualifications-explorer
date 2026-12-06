"""Read-only official-source audit of ten future-empty national qualifications."""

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
AUDIT = ROOT / "audit_fifth_ten_national_public_2027_recheck_20261206_agent.json"
RAW_DIR = ROOT / "raw" / "fifth_ten_national_public_2027_recheck_20261206_agent"
SOURCES = {
    "kuksiwon_occupational_therapist": "https://www.kuksiwon.or.kr/subcnt/c_2015/1/view.do?itm_seq=13&seq=7",
    "kuksiwon_hygienist": "https://www.kuksiwon.or.kr/subcnt/c_2021/1/view.do?itm_seq=27&seq=7",
    "kuksiwon_dental_technician": "https://www.kuksiwon.or.kr/subcnt/c_2016/1/view.do?seq=7",
    "kuksiwon_2027_cbt_transition": "https://www.kuksiwon.or.kr/cnt/c_2033/view.do",
    "keep_environmental_home": "https://www.keep.go.kr/license/cmmn/index.do",
    "keep_environmental_notice_list": "https://www.keep.go.kr/license/cmmn/cop/bbs/notice/selectList.do?pageIndex=1",
    "keep_environmental_written_list": "https://www.keep.go.kr/license/cmmn/wtstPlace/written/selectList.do",
    "keep_environmental_practical_list": "https://www.keep.go.kr/license/cmmn/wtstPlace/practical/selectList.do",
    "arte_cultural_qualification": "https://arte.or.kr/business/professionalTraining/history/intro/index.do",
    "arte_cultural_notice_list": "https://arte.or.kr/information/notice/Notice_BoardList.do?page_no=1&search_key=tit&search_keyword=%EB%AC%B8%ED%99%94%EC%98%88%EC%88%A0%EA%B5%90%EC%9C%A1%EC%82%AC",
    "seaman_annual_schedule": "https://lems.seaman.or.kr/Lems/LAExamSchedule/selectLAExamScheduleView.do",
    "seaman_notice_list": "https://lems.seaman.or.kr/CInformation/Notice/selectNoticeList.do",
    "forest_education_qualification": "https://edu.forest.go.kr/contentViewer.do?cntnsId=46&menuId=007001",
    "forest_training_notices": "https://edu.forest.go.kr/tim/etm/selectTrnsRcrtPbannList.do",
    "rda_healing_portal": "https://www.agrohealing.go.kr/",
    "rda_healing_2026_first_grade": "https://www.rda.go.kr/board/board.do?dataNo=100000811821&mode=view&prgId=nei_ancmttEntry",
    "rda_healing_2026_second_grade": "https://rda.go.kr/board/board.do?boardId=ancmtt&currPage=1&dataNo=100000811822&menu_id=pun&mode=updateCnt&prgId=nei_ancmttEntry",
}
TARGETS = (
    ("NP:작업치료사", "kuksiwon_occupational_therapist", "2026_only_in_current_issuer_schedule", "일정 공개 안됨",
     "국시원 직종별 페이지는 2026-12-05 시험과 12-23 발표를 표시한다. 2027년 제55회부터 CBT라는 공지는 시험 방식 시행 시점이지 정확한 시험 날짜가 아니다."),
    ("NP:위생사", "kuksiwon_hygienist", "2026_only_in_current_issuer_schedule", "일정 공개 안됨",
     "국시원 직종별 페이지는 2026-11-21 시험과 12-09 발표까지다. 2028 제50회 출제범위 변경 공지는 2027 시행일이 아니다."),
    ("NP:치과기공사", "kuksiwon_dental_technician", "2026_only_in_current_issuer_schedule", "일정 공개 안됨",
     "국시원 직종별 페이지는 2026-11-28 시험과 12-17 발표를 표시한다. 2027 회차의 정확한 날짜는 이 직종 화면에 없다."),
    ("NP:환경교육사", "keep_environmental_practical_list", "no_2027_round_in_reviewed_assessment_lists", "아직 확인 못함",
     "환경교육사 필기·실기 평가는 급수 및 양성기관별로 열린다. 검토한 공지·신청 목록의 최신 실기평가일은 2026-12-05로, 한 기관의 평가를 전체 급수에 복사할 수 없다. 공식 홈페이지의 자격취득자 4,080명은 누적 대상 조사 표기다."),
    ("NP:문화예술교육사", "arte_cultural_qualification", "qualification_review_no_common_exam", "일정 공개 안됨",
     "한국문화예술교육진흥원은 교육과정 이수·자격교부 심사를 운영한다. 2026 자격교부 접수일은 공통 자격시험일이 아니다."),
    ("NP:의료관리자", "seaman_annual_schedule", "2026_only_in_current_issuer_schedule", "일정 공개 안됨",
     "한국해양수산연수원 연간표는 2026 정기 제1~4회 의료관리자 자격시험까지 표시한다. 2027 연간표는 검토 화면에 없다."),
    ("NP:산지경매사", "seaman_annual_schedule", "2027_date_not_found_in_reviewed_sources", "아직 확인 못함",
     "한국해양수산연수원 연간표의 산지경매사 2026 표는 회차가 비어 있다. 다른 경매사나 Q-Net 경매사 종목의 날짜를 이 자격으로 옮기지 않는다."),
    ("NP:선박조리사", "seaman_annual_schedule", "2026_only_in_current_issuer_schedule", "일정 공개 안됨",
     "한국해양수산연수원 2026 월별 자격시험 일자는 11월까지이며 2027 날짜는 표시하지 않는다. 시험 시행·합격 발표는 별도 공고한다는 안내를 지킨다."),
    ("NP:산림교육전문가", "forest_education_qualification", "provider_training_and_evaluation_no_common_exam", "일정 공개 안됨",
     "산림청 숲교육 포털은 지정 양성기관 전문과정 수료 및 평가로 취득한다고 설명한다. 2027 교육생 모집은 기관별 교육 일정이지 전국 공통시험일이 아니다."),
    ("NP:치유농업사", "rda_healing_2026_first_grade", "2027_announcement_not_found_in_reviewed_official_portal", "아직 확인 못함",
     "농촌진흥청 치유농업 포털의 웹 렌더링 공고는 2026년 1·2급 자격시험과 결과 조회까지다. 직접 수집한 포털은 빈 셸이고 2027 시행계획 원문을 찾지 못했으므로 2026 회차를 연장하지 않는다."),
)


def snapshot(pair: tuple[str, str]) -> dict:
    name, url = pair
    try:
        response = requests.get(url, timeout=25, headers={"User-Agent": "Mozilla/5.0"})
        raw = response.content
        RAW_DIR.mkdir(parents=True, exist_ok=True)
        path = RAW_DIR / f"{name}.html"
        path.write_bytes(raw)
        text = " ".join(BeautifulSoup(response.text, "html.parser").stripped_strings)
        access = "retrieved"
        if any(x in text[:2000] for x in (
            "방문자 확인", "Access Denied", "Web Page Blocked", "비정상 접근으로 인하여",
            "자동등록방지를 위해")):
            access = "blocked"
        elif response.status_code >= 400:
            access = "http_error"
        elif len(text) < 150:
            access = "empty_or_javascript_shell"
        return {"name": name, "url": url, "raw_path": path.relative_to(ROOT).as_posix(),
                "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw),
                "http_status": response.status_code, "access": access,
                "contains_2027_text_anywhere": "2027" in text,
                "contains_2026_text_anywhere": "2026" in text}
    except requests.RequestException as exc:
        return {"name": name, "url": url, "access": "fetch_error", "error": str(exc)}


def qualification_row(db: sqlite3.Connection, identifier: str) -> dict:
    row = db.execute(
        "SELECT q.name,q.grade,q.family,q.managing_body,COUNT(e.id),"
        "SUM(CASE WHEN COALESCE(e.exam_end,e.exam_start)>='2026-12-06' THEN 1 ELSE 0 END) "
        "FROM qualification q LEFT JOIN exam_event e ON e.qualification_id=q.id "
        "WHERE q.id=? GROUP BY q.id", (identifier,)
    ).fetchone()
    assert row is not None, identifier
    return {"qualification_id": identifier, "name": row[0], "grade": row[1],
            "family": row[2], "managing_body": row[3],
            "saved_events": row[4], "future_or_ongoing_event_windows": row[5]}


def capture() -> None:
    with ThreadPoolExecutor(max_workers=5) as pool:
        snapshots = list(pool.map(snapshot, SOURCES.items()))
    with sqlite3.connect(f"file:{ROOT / 'catalog.sqlite3'}?mode=ro", uri=True) as db:
        rows = []
        for identifier, source, status, ui_status, note in TARGETS:
            row = qualification_row(db, identifier)
            assert row["future_or_ongoing_event_windows"] == 0, identifier
            row.update({"main_source_snapshot": source, "future_exam_date_status": status,
                        "recommended_ui_status": ui_status, "evidence_and_scope": note,
                        "cumulative_unique_acquirer_threshold": "not required for no import; no examinee summation"})
            rows.append(row)
        previously_imported = db.execute(
            "SELECT qualification_id,exam_start,result_date FROM exam_event WHERE id=?",
            ("seaman-2027-aquatic-disease-notice:1",),
        ).fetchone()
        assert previously_imported == ("NP:수산질병관리사", "2027-01-30", "2027-02-04")
    data = {
        "checked_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "scope": "Ten newly selected national qualifications with no 2026-12-06+ saved exam window",
        "official_snapshots": snapshots,
        "qualifications": rows,
        "excluded_existing_future_round": {"qualification_id": previously_imported[0],
                                           "exam_start": previously_imported[1],
                                           "result_date": previously_imported[2],
                                           "reason": "2027 round 24 was already imported; do not duplicate it"},
        "web_rendered_official_observations": [
            {"source": "rda_healing_portal", "url": SOURCES["rda_healing_portal"],
             "observation": "2026 first- and second-grade 치유농업사 exam notices and 2026 results are visible; no 2027 exam notice in the inspected homepage view",
             "limitation": "Direct Python fetch was an empty shell; this does not prove that no 2027 announcement exists elsewhere."},
        ],
        "new_verified_future_exam_dates_to_import": [],
        "database_written": False,
        "interpretation_limit": "A current page or page-one notice list bounds the observation. A 2027 testing-method change, course, qualification review, or result day is not itself an upcoming exam.\nNo new importer is appropriate without an exact future exam round.",
    }
    AUDIT.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"targets": len(rows), "snapshots": len(snapshots),
                      "access": {x["name"]: x["access"] for x in snapshots}}, ensure_ascii=False))


def verify() -> None:
    audit = json.loads(AUDIT.read_text(encoding="utf-8"))
    assert len(audit["qualifications"]) == 10
    assert len({x["qualification_id"] for x in audit["qualifications"]}) == 10
    assert audit["new_verified_future_exam_dates_to_import"] == []
    assert audit["database_written"] is False
    with sqlite3.connect(f"file:{ROOT / 'catalog.sqlite3'}?mode=ro", uri=True) as db:
        for row in audit["qualifications"]:
            assert qualification_row(db, row["qualification_id"])["name"] == row["name"]
    for item in audit["official_snapshots"]:
        if "raw_path" not in item:
            continue
        raw = (ROOT / item["raw_path"]).read_bytes()
        assert len(raw) == item["bytes"]
        assert hashlib.sha256(raw).hexdigest() == item["sha256"]
    anchors = {
        "kuksiwon_occupational_therapist": ("작업치료사", "2026. 12. 5."),
        "kuksiwon_hygienist": ("위생사", "2026. 11. 21."),
        "kuksiwon_dental_technician": ("치과기공사", "2026. 11. 28."),
        "seaman_annual_schedule": ("2026년도 의료관리자", "2026년도 산지경매사", "2026년도 선박조리사"),
        "forest_education_qualification": ("양성과정", "평가"),
        "rda_healing_2026_first_grade": ("2026년 1급 치유농업사", "시행계획"),
        "rda_healing_2026_second_grade": ("2026년 2급 치유농업사", "시행계획"),
    }
    by_name = {item["name"]: item for item in audit["official_snapshots"]}
    for name, required in anchors.items():
        item = by_name[name]
        assert item["access"] == "retrieved", name
        text = " ".join(BeautifulSoup((ROOT / item["raw_path"]).read_text(
            encoding="utf-8", errors="replace"), "html.parser").stripped_strings)
        for phrase in required:
            assert phrase in text, (name, phrase)
    print(json.dumps({"verified": True, "audit": AUDIT.name}, ensure_ascii=False))


if __name__ == "__main__":
    verify() if "--verify" in sys.argv else capture()
