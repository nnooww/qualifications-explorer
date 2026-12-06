"""Read-only, source-locked audit of ten more national professional credentials."""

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
import requests
from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw" / "eighth_ten_national_public_2027_recheck_20261206_agent"
AUDIT = ROOT / "audit_eighth_ten_national_public_2027_recheck_20261206_agent.json"
SOURCES = {
    "horsepia_national_qualifications": "https://horsepia.com/hp/pa/hq/HQ0010C_001_001_001.do",
    "horsepia_registration_latest": "https://www.horsepia.com/hp/pa/hq/PAHQ2010/list.do",
    "housing_law_current_article67": "https://www.law.go.kr/lsLinkCommonInfo.do?chrClsCd=010202&lsJoLnkSeq=1032312819",
    "korean_teacher_2027_review_notice": "https://klp.korean.go.kr/certif/inform/35632",
    "forest_wood_grade_requirements": "https://winz.forest.go.kr/usr/edu/tem/selectTmbrEdctnGradEvltnIntrdView.do",
    "forest_wood_structure_requirements": "https://winz.forest.go.kr/usr/edu/tem/selectTmbrEdctnWstexIntrdView.do",
    "forest_technician_issue_procedure": "https://ftims.forest.go.kr/FTIMS/htmlView.do?htmlUrl=HTML%2Feng%2FEngInfomation01&menuNo=2200100100",
    "forest_sports_2026_training_notice": "https://fotilms.forest.go.kr/prtcpnt/board/commonBoardDataView.do?bbs_code=1&ntt_sn=1498",
    "forest_tree_treatment_qa_pdf": "https://forest.go.kr/newkfsweb/cmm/fms/BoardFileDown.do?atchFileId=FILE_000000000730737&bbsId=BBSMSTR_1031&dwldHistYn=N&fileSn=0",
}
TARGETS = (
    ("NP:말조련사", "horsepia_registration_latest", "일정 공개 안됨", "한국마사회 최신 원서접수 목록 첫 페이지는 2026년 제15회까지 표시. 2025년까지 공식 취득현황 758명이며 2026년 누적 1,000명 초과 여부는 확인되지 않아 날짜 수입 보류."),
    ("NP:장제사", "horsepia_registration_latest", "일정 공개 안됨", "한국마사회 최신 원서접수 목록 첫 페이지는 2026년 제15회까지 표시. 2025년까지 공식 취득현황 109명이며 2026년 누적 1,000명 초과 여부는 확인되지 않아 날짜 수입 보류."),
    ("NP:재활승마지도사", "horsepia_registration_latest", "일정 공개 안됨", "한국마사회 최신 원서접수 목록 첫 페이지는 2026년 제15회까지 표시. 2025년까지 공식 취득현황 490명이며 2026년 누적 1,000명 초과 여부는 확인되지 않아 날짜 수입 보류."),
    ("NP:주택관리사", "housing_law_current_article67", "공통 시험일 없음", "법 제67조상 주택관리사보 시험 합격 후 실무경력을 갖춰 주택관리사 자격증을 발급받는다. 2027 주택관리사보 시험은 별도 QN:S:9744에 기록돼 있으며 주택관리사 취득의 공통 시험일로 복사하지 않는다."),
    ("NP:한국어교원", "korean_teacher_2027_review_notice", "공통 시험일 없음", "국립국어원은 2027년 개인 자격심사 3회 접수·결과일을 공고했다. 이는 자격심사이지 시험일이 아니다. 별도 QN:S:9660 한국어교육능력검정시험 2027 회차와 구별한다."),
    ("NP:목재등급평가사", "forest_wood_grade_requirements", "공통 시험일 없음", "산림청 목재정보서비스에 양성교육 이수, 자격기준 충족 후 지방산림청 등록 절차가 명시된다. 교육기관별 일정은 전국 공통 자격시험일이 아니다."),
    ("NP:목구조기술자", "forest_wood_structure_requirements", "공통 시험일 없음", "산림청 목재정보서비스의 시공·관리기술자 기준은 지정 양성기관 교육시간·경력 등으로 구분된다. 기관별 교육 평가일은 공통 시험일이 아니다."),
    ("NP:산림기술자", "forest_technician_issue_procedure", "공통 시험일 없음", "산림기술정보체계는 국가기술자격·경력·교육 이수 증빙을 내고 자격증을 신청하는 절차를 안내한다. 기초 국가기술자격 시험을 이 자격의 자체 시험일로 중복 기록하지 않는다."),
    ("NP:산림레포츠지도사", "forest_sports_2026_training_notice", "공통 시험일 없음", "산림청 산림교육원은 2026년 제2기 양성과정 교육기간을 공지했다. 해당 기간은 교육이며 전국 공통 자격시험일이 아니다."),
    ("NP:수목치료기술자", "forest_tree_treatment_qa_pdf", "공통 시험일 없음", "산림청 공식 Q&A 6쪽은 지정 양성기관 교육·기관 자체 시험평가 후 취득한다고 구분한다. 나무의사 국가자격시험일을 복사하지 않는다."),
)


def _fetch(item: tuple[str, str]) -> dict:
    key, url = item
    try:
        response = requests.get(url, timeout=35, headers={"User-Agent": "Mozilla/5.0"})
        data = response.content
        suffix = ".pdf" if key.endswith("_pdf") else ".html"
        path = RAW / f"{key}{suffix}"
        path.write_bytes(data)
        access = "retrieved" if response.status_code == 200 else f"http_{response.status_code}"
        if suffix == ".pdf" and not data.startswith(b"%PDF"):
            access = "non_pdf_response"
        if suffix == ".html":
            visible = " ".join(BeautifulSoup(data, "html.parser").stripped_strings)
            if "방문자 확인" in visible[:1000] or "Access Denied" in visible[:1000]:
                access = "blocked"
            elif len(visible) < 150:
                access = "empty_or_javascript_shell"
        return {"key": key, "url": response.url, "path": path.relative_to(ROOT).as_posix(),
                "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data),
                "http_status": response.status_code, "access": access}
    except requests.RequestException as exc:
        return {"key": key, "url": url, "access": "fetch_error", "error": str(exc)}


def capture() -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        sources = list(pool.map(_fetch, SOURCES.items()))
    with closing(sqlite3.connect(f"file:{ROOT / 'catalog.sqlite3'}?mode=ro", uri=True)) as db:
        targets = []
        for qid, source, status, note in TARGETS:
            row = db.execute(
                "SELECT q.name,q.family,q.grade,q.managing_body,COUNT(e.id),"
                "SUM(CASE WHEN COALESCE(e.exam_end,e.exam_start)>='2026-12-06' THEN 1 ELSE 0 END) "
                "FROM qualification q LEFT JOIN exam_event e ON e.qualification_id=q.id "
                "WHERE q.id=? GROUP BY q.id", (qid,),
            ).fetchone()
            assert row is not None and row[1] == "national_professional" and row[5] == 0, (qid, row)
            targets.append({"qualification_id": qid, "name": row[0], "family": row[1],
                            "grade": row[2], "managing_body_at_audit": row[3],
                            "saved_events": row[4], "future_or_ongoing_events": row[5],
                            "primary_source": source, "recommended_ui_status": status,
                            "evidence_and_scope": note})
        separate_exam_rows = {
            qid: db.execute("SELECT name,COUNT(e.id),MIN(CASE WHEN COALESCE(e.exam_end,e.exam_start)>='2026-12-06' THEN e.exam_start END) "
                            "FROM qualification q LEFT JOIN exam_event e ON e.qualification_id=q.id WHERE q.id=? GROUP BY q.id", (qid,)).fetchone()
            for qid in ("QN:S:9744", "QN:S:9660")
        }
    AUDIT.write_text(json.dumps({
        "captured_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "as_of_date": "2026-12-06",
        "decision": "No new exam_event imported. Three horse-industry credentials lack a published 2027 round in the official latest registration list and have no directly verified cumulative >1,000 acquirers; seven other rows have no single qualification-exam calendar.",
        "horsepia_acquirers_2012_through_2025": {"말조련사": 758, "장제사": 109, "재활승마지도사": 490},
        "horsepia_2026_acquirer_count": "not shown on current official cumulative table; current threshold cannot be decided",
        "korean_teacher_2027_personal_review_not_exam": {
            "notice_date": "2026-12-04",
            "application_windows": [["2027-03-03", "2027-03-10"], ["2027-08-25", "2027-09-01"], ["2027-12-03", "2027-12-10"]],
            "result_dates": ["2027-05-07", "2027-11-05", "2028-02-04"],
            "event_imported": False,
        },
        "separate_qnet_qualification_rows": separate_exam_rows,
        "official_search_scope": [
            "한국마사회 Horsepia 원서접수 최신 1페이지 및 자격별 누적 취득현황",
            "국립국어원 2027년 한국어교원 개인 자격심사 공고",
            "공동주택관리법 현행 제67조와 별도 Q-Net 주택관리사보 행",
            "산림청 목재정보서비스·산림기술정보체계·산림교육원·수목진료 Q&A",
        ],
        "sources": sources, "targets": targets,
        "no_importer_reason": "No official future exam dates for the exact three horse-industry IDs; personal review, training, institutional evaluation, and separate Q-Net exams must not be misassigned.",
        "shared_database_written": False,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    verify()


def verify() -> None:
    audit = json.loads(AUDIT.read_text(encoding="utf-8"))
    assert len(audit["targets"]) == 10 and len(audit["sources"]) == 9
    assert len({t["qualification_id"] for t in audit["targets"]}) == 10
    checks = {
        "horsepia_national_qualifications": ("말조련사", "장제사", "재활승마지도사", "758", "109", "490"),
        "horsepia_registration_latest": ("제 15 회", "2026.05.30", "장제사", "말조련사"),
        "housing_law_current_article67": ("제67조", "주택관리사보", "실무 경력"),
        "korean_teacher_2027_review_notice": ("2027년 한국어교원 자격 심사 일정 공고", "심사 신청 접수", "2027. 3. 3.", "2028. 2. 4."),
        "forest_wood_grade_requirements": ("목재등급평가사란", "양성교육 이수", "지방산림청"),
        "forest_wood_structure_requirements": ("목구조기술자란", "목구조시공기술자", "양성기관"),
        "forest_technician_issue_procedure": ("산림기술자 자격증 신청 방법", "신청서류", "국가기술자격 취득사항"),
        "forest_sports_2026_training_notice": ("산림레포츠지도사양성과정", "2026. 8.24.", "교육기간"),
    }
    for source in audit["sources"]:
        assert source["access"] == "retrieved", source
        data = (ROOT / source["path"]).read_bytes()
        assert hashlib.sha256(data).hexdigest() == source["sha256"] and len(data) == source["bytes"]
        if source["key"] in checks:
            visible = " ".join(BeautifulSoup(data, "html.parser").stripped_strings)
            for phrase in checks[source["key"]]:
                assert phrase in visible, (source["key"], phrase)
    pdf = next(s for s in audit["sources"] if s["key"] == "forest_tree_treatment_qa_pdf")
    with fitz.open(ROOT / pdf["path"]) as doc:
        p6 = doc[5].get_text().replace(" ", "").replace("\n", "")
        assert "수목치료기술자" in p6 and "양성기관에서실시하는시험평가" in p6
    assert audit["separate_qnet_qualification_rows"]["QN:S:9744"][0] == "주택관리사보"
    assert audit["separate_qnet_qualification_rows"]["QN:S:9660"][0] == "한국어교육능력검정시험"


if __name__ == "__main__":
    if sys.argv[1:] == ["--verify"]:
        verify()
        print("Verified 10 exact IDs and 9 official source snapshots")
    elif len(sys.argv) == 1:
        capture()
        print("Audited 10 qualifications; no event imported")
    else:
        raise SystemExit("Usage: python audit_eighth_ten_national_public_2027_recheck_20261206_agent.py [--verify]")
