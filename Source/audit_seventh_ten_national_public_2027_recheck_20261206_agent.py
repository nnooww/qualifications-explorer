"""Read-only official-source audit of ten more future-empty national credentials."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import fitz
import openpyxl
import requests
from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
AUDIT = ROOT / "audit_seventh_ten_national_public_2027_recheck_20261206_agent.json"
RAW_DIR = ROOT / "raw" / "seventh_ten_national_public_2027_recheck_20261206_agent"
HTML_SOURCES = {
    "qnet_jeongsu_2027_notice": "https://www.q-net.or.kr/man004.do?ARTL_SEQ=5282727&BOARD_ID=Q001&gId=54&gSite=L&id=man00402",
    "water_act_current_article24": "https://www.law.go.kr/LSW/lsLinkCommonInfo.do?chrClsCd=010202&lsJoLnkSeq=1029748275",
    "teacher_current_article21": "https://www.law.go.kr/lsLawLinkInfo.do?chrClsCd=010202&lsJoLnkSeq=900637947",
    "teacher_examination_eligibility": "https://www.law.go.kr/LSW/lsLinkCommonInfo.do?chrClsCd=010202&lsJoLnkSeq=1025517239",
    "childcare_director_current_requirements": "https://chrd.childcare.go.kr/ctis/content/fcl_kind_01_1.jsp",
    "idol_care_qualification_process": "https://idolbomsa.idolbom.go.kr/certaply/aplyInfo",
}
MENTAL_HEALTH_PDF_URL = "https://www.law.go.kr/LSW/flDownload.do?flSeq=170826879"
QNET_PDF_PARAMS = {
    "id": "man00402s01", "gSite": "L", "gId": "54", "fileCode": "R001",
    "BOARD_ID": "Q001", "ARTL_SEQ": "5282727", "filePath": "bbs/Q001/Q001_2271841",
    "fileName": "2027년도 제41회, 제42회, 제43회 정수시설운영관리사 자격시험 시행계획 공고.pdf",
    "fileSeq": "2271841", "href": "0",
}
QNET_STATS_PARAMS = {
    "id": "cst00302s01", "gSite": "Q", "gId": "", "fileCode": "R001",
    "filePath": "bbs/Q008/Q008_2265418",
    "fileName": "정수시설운영관리사 통계현황(3~39회)_큐넷공고용.xlsx",
    "fileSeq": "2265418", "artlSeq": "5273524", "href": "0",
}
TARGETS = (
    ("QN:S:9741", "qnet_jeongsu_2027_notice", "published_restricted_2027_special_second_exam_import_held", "적용 보류",
     "3급 일반 검정형은 2026-08-17부터 폐지됐지만 3급 자격은 양성과정 이수형으로 유지. 2027-06-12 제42회 3급 2차 특별시험은 제37~40회 3급 1차 합격자만 대상, 정기 접수 2027-05-10~14, 발표 2027-08-18. Q-Net 통계의 2차 합격 2,205는 제3~39회 집계로, 직접 명시된 누적 고유 자격취득자 수가 아니므로 사용자 1,000명 기준 확인 전 수입 보류."),
    ("NP:보건교사", "teacher_current_article21", "qualification_review_not_hiring_exam", "공통 시험일 없음",
     "현행 초·중등교육법 제21조 교원자격과 교원 임용후보자 선정경쟁시험은 별개. 보건교사 자격 발급을 2027 공립 교원 임용시험일로 표시하지 않는다."),
    ("NP:사서교사", "teacher_current_article21", "qualification_review_not_hiring_exam", "공통 시험일 없음",
     "현행 초·중등교육법 제21조 교원자격과 교원 임용후보자 선정경쟁시험은 별개. 사서교사는 사서자격증과도 서로 다른 ID다."),
    ("NP:영양교사", "teacher_current_article21", "qualification_review_not_hiring_exam", "공통 시험일 없음",
     "영양교사 교원자격은 자격기준·교원자격검정 절차에 따른다. 임용시험 일정은 자격증 취득일정이 아니다."),
    ("NP:전문상담교사", "teacher_current_article21", "qualification_review_not_hiring_exam", "공통 시험일 없음",
     "전문상담교사 1·2급은 초·중등교육법의 교원자격. 임용시험이나 별도 민간 상담자격 시험일을 복사하지 않는다."),
    ("NP:정교사", "teacher_current_article21", "qualification_review_not_hiring_exam", "공통 시험일 없음",
     "정교사 1·2급은 교원자격기준을 충족해 검정·수여받는 자격. 교원자격검정령 시험검정 대상 목록에는 정교사가 없고 임용시험은 취업 선발이다."),
    ("NP:어린이집원장", "childcare_director_current_requirements", "education_experience_review_no_common_exam", "공통 시험일 없음",
     "어린이집 원장 자격은 보육 경력·기초 자격·사전직무교육 등을 서류 심사한다. 기관별 교육 일정은 전국 공통 자격시험일이 아니다."),
    ("NP:아이돌봄사", "idol_care_qualification_process", "applicant_specific_online_aptitude_no_common_date", "공통 시험일 없음",
     "2026 신설 국가자격은 교육 수료·결격사유 확인 후 신청자별 온라인 적성·인성검사로 진행된다. 각 신청자에게 안내되는 검사 기한은 공통 시험일이 아니다."),
    ("NP:정신건강간호사", "mental_health_training_rule", "supervised_training_no_common_exam", "공통 시험일 없음",
     "2026 현행 정신건강전문요원 수련규정에 정신건강간호사가 포함된다. 지정 수련기관의 모집·평가와 간호사 면허시험은 별개다."),
    ("NP:정신건강작업치료사", "mental_health_training_rule", "supervised_training_no_common_exam", "공통 시험일 없음",
     "2026 현행 정신건강전문요원 수련규정에 정신건강작업치료사가 포함된다. 작업치료사 국가시험 날짜를 이 전문요원 자격에 중복 수입하지 않는다."),
)


def _get_html(pair: tuple[str, str]) -> dict:
    key, url = pair
    try:
        response = requests.get(url, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
        data = response.content
        RAW_DIR.mkdir(parents=True, exist_ok=True)
        path = RAW_DIR / f"{key}.html"
        path.write_bytes(data)
        text = " ".join(BeautifulSoup(data, "html.parser").stripped_strings)
        access = "retrieved"
        if response.status_code >= 400:
            access = "http_error"
        elif any(x in text[:1500] for x in ("방문자 확인", "Access Denied", "서비스 접속이 차단")):
            access = "blocked"
        elif len(text) < 150:
            access = "empty_or_javascript_shell"
        return {"key": key, "url": url, "raw_path": path.relative_to(ROOT).as_posix(),
                "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data),
                "http_status": response.status_code, "access": access}
    except requests.RequestException as exc:
        return {"key": key, "url": url, "access": "fetch_error", "error": str(exc)}


def _get_binary(key: str, params: dict, suffix: str) -> dict:
    response = requests.get(
        "https://www.q-net.or.kr/man004.do" if suffix == ".pdf" else "https://www.q-net.or.kr/cst003.do",
        params=params, timeout=35,
        headers={"User-Agent": "Mozilla/5.0", "Referer": HTML_SOURCES["qnet_jeongsu_2027_notice"]},
    )
    response.raise_for_status()
    assert response.content.startswith(b"%PDF" if suffix == ".pdf" else b"PK"), key
    path = RAW_DIR / f"{key}{suffix}"
    path.write_bytes(response.content)
    return {"key": key, "url": response.url, "raw_path": path.relative_to(ROOT).as_posix(),
            "sha256": hashlib.sha256(response.content).hexdigest(), "bytes": len(response.content),
            "http_status": response.status_code, "access": "retrieved"}


def capture() -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        sources = list(pool.map(_get_html, HTML_SOURCES.items()))
    sources.append(_get_binary("qnet_jeongsu_2027_41_43_official", QNET_PDF_PARAMS, ".pdf"))
    sources.append(_get_binary("qnet_jeongsu_3_39_statistics", QNET_STATS_PARAMS, ".xlsx"))
    response = requests.get(MENTAL_HEALTH_PDF_URL, timeout=35, headers={"User-Agent": "Mozilla/5.0"})
    response.raise_for_status()
    assert response.content.startswith(b"%PDF")
    mental_path = RAW_DIR / "mental_health_training_rule.pdf"
    mental_path.write_bytes(response.content)
    sources.append({"key": "mental_health_training_rule", "url": response.url,
                    "raw_path": mental_path.relative_to(ROOT).as_posix(),
                    "sha256": hashlib.sha256(response.content).hexdigest(),
                    "bytes": len(response.content), "http_status": response.status_code,
                    "access": "retrieved"})
    with closing(sqlite3.connect(f"file:{ROOT / 'catalog.sqlite3'}?mode=ro", uri=True)) as db:
        rows = []
        for qid, source, status, ui_status, note in TARGETS:
            row = db.execute(
                "SELECT q.name,q.grade,q.family,q.managing_body,COUNT(e.id),"
                "SUM(CASE WHEN COALESCE(e.exam_end,e.exam_start)>='2026-12-06' THEN 1 ELSE 0 END) "
                "FROM qualification q LEFT JOIN exam_event e ON e.qualification_id=q.id "
                "WHERE q.id=? GROUP BY q.id", (qid,),
            ).fetchone()
            assert row is not None and row[2] == "national_professional" and row[5] == 0, (qid, row)
            rows.append({"qualification_id": qid, "name": row[0], "grade": row[1],
                         "family": row[2], "managing_body_at_audit": row[3],
                         "saved_events": row[4], "future_or_ongoing_event_windows": row[5],
                         "main_source_snapshot": source, "future_exam_date_status": status,
                         "recommended_ui_status": ui_status, "evidence_and_scope": note})
    AUDIT.write_text(json.dumps({
        "captured_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "as_of_date": "2026-12-06",
        "decision": "No new event imported. One restricted 3rd-grade special second exam is published but held for directly verified cumulative unique acquirer count; nine other qualifications have no common certification exam calendar.",
        "qnet_3rd_grade": {
            "qualification_id": "QN:S:9741", "credential_active": True,
            "regular_exam_ended_on": "2026-08-16", "route_after_2026_08_17": "3rd-grade training-course completion",
            "restricted_event": {"label": "제37~40회 3급 1차 합격자 대상 제42회 2차 특별시험",
                                 "application_start": "2027-05-10", "application_end": "2027-05-14",
                                 "exam_date": "2027-06-12", "result_date": "2027-08-18", "official_pdf_page": 2},
            "statistics": {"qnet_3rd_to_39th_second_exam_passes_total": 2205,
                           "meaning": "A sum of grade-3 second-stage passes across rounds, not a directly named count of unique certificate holders or cumulative unique acquirers.",
                           "official_xlsx_sheet": "Sheet1", "official_xlsx_row": 8,
                           "grade_cell": "B8", "pass_count_cell": "I8"},
            "import_decision": "held_until_direct_official_cumulative_unique_acquirer_count_above_1000",
        },
        "official_search_scope": [
            "site:pro.kwwa.or.kr 2027 정수시설운영관리사 3급 이수평가",
            "site:moe.go.kr 2027 보건교사 사서교사 영양교사 전문상담교사 자격증 취득 시험",
            "site:mogef.go.kr 2027 아이돌봄사 적성 검사",
        ],
        "sources": sources, "targets": rows,
        "no_importer_reason": "The only exact future date has a restricted cohort and lacks directly proven >1,000 cumulative unique acquirers; other dates found are hiring, training, or separate credential exams.",
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    verify()


def verify() -> None:
    audit = json.loads(AUDIT.read_text(encoding="utf-8"))
    assert len(audit["targets"]) == 10 and len(audit["sources"]) == 9
    assert len({x["qualification_id"] for x in audit["targets"]}) == 10
    sources = {s["key"]: s for s in audit["sources"]}
    for source in sources.values():
        assert source["access"] == "retrieved", source
        data = (ROOT / source["raw_path"]).read_bytes()
        assert len(data) == source["bytes"] and hashlib.sha256(data).hexdigest() == source["sha256"]
        if source["key"] in HTML_SOURCES:
            text = " ".join(BeautifulSoup(data, "html.parser").stripped_strings)
            anchors = {
                "qnet_jeongsu_2027_notice": ("제41회", "제42회", "제43회", "정수시설운영관리사"),
                "water_act_current_article24": ("제24조", "3급 자격은 양성과정"),
                "teacher_current_article21": ("제21조", "사서교사", "전문상담교사"),
                "teacher_examination_eligibility": ("제24조", "준교사", "실기교사"),
                "childcare_director_current_requirements": ("어린이집 원장", "한국영유아보육·교육진흥원"),
                "idol_care_qualification_process": ("적성", "인성", "자격증 발급"),
            }
            for phrase in anchors[source["key"]]:
                assert phrase in text, (source["key"], phrase)
    with fitz.open(ROOT / sources["mental_health_training_rule"]["raw_path"]) as doc:
        first = doc[0].get_text().replace(" ", "").replace("\n", "")
        assert "정신건강간호사" in first and "정신건강작업치료사" in first
        assert "수련과정" in first and "2026.10.13." in first
    with fitz.open(ROOT / sources["qnet_jeongsu_2027_41_43_official"]["raw_path"]) as doc:
        first, second = doc[0].get_text(), doc[1].get_text()
        assert "3급 검정형 자격시험 폐지" in first
        assert "제37회~ 제40회" in second and "제42회" in second
        assert "6. 12.(토)" in second and "8. 18.(수)" in second
    book = openpyxl.load_workbook(ROOT / sources["qnet_jeongsu_3_39_statistics"]["raw_path"], read_only=True, data_only=True)
    try:
        sheet = book["Sheet1"]
        assert sheet["B8"].value == "3급" and sheet["I8"].value == 2205
    finally:
        book.close()


if __name__ == "__main__":
    if sys.argv[1:] == ["--verify"]:
        verify()
        print("Verified 10 exact IDs, 9 official sources and 3rd-grade special-event scope")
    elif len(sys.argv) == 1:
        capture()
        print("Audited 10 qualifications; future special exam held, no importer")
    else:
        raise SystemExit("Usage: python audit_seventh_ten_national_public_2027_recheck_20261206_agent.py [--verify]")
