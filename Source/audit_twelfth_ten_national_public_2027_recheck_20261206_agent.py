"""Read-only official-source audit of ten more national professional rows."""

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
RAW = ROOT / "raw" / "twelfth_ten_national_public_2027_recheck_20261206_agent"
AUDIT = ROOT / "audit_twelfth_ten_national_public_2027_recheck_20261206_agent.json"
SOURCES = {
    "kiat_technology_trader_2026": "https://www.kiat.or.kr/front/board/boardContentsView.do?board_id=90&contents_id=cf53d83a4abc4abeb9c48d9fe2304793",
    "bcdm_company_disaster_2026": "https://www.bcdm.or.kr/examinfo/edmApplication.asp",
    "bcdm_disaster_specialist_2026": "https://bcdm.or.kr/examinfo/pdmInfo.asp",
    "arte_arts_educator_process": "https://arte.or.kr/business/professionalTraining/history/intro/index.do",
    "museum_curator_process": "https://www.museum.go.kr/curator/contents/guide.do",
    "kwwa_pipe_manager_2026_30": "https://pro.kwwa.or.kr/pipe12/cs/noticeDetail/6053",
    "keep_environment_educator_2026": "https://www.keep.go.kr/license/cmmn/wtstPlace/practical/selectList.do?pageIndex=3",
    "koroad_driver_exam_booking": "https://www.safedriving.or.kr/drvLicnsExam/selectDrvLicnsExamSchedule.do",
    "kma_weather_licence_process": "https://www.weather.go.kr/kma/biz/biz_license01.jsp",
    "moel_vocational_teacher_process": "https://www.moel.go.kr/faq/faqView.do?seqRepeat=390",
}
REUSE = ROOT / "raw" / "national_six_20261206_agent" / "kwwa_notice_30.html"
TARGETS = (
    ("NP:기술거래사", "kiat_technology_trader_2026", "아직 확인 못함", "한국산업기술진흥원 2026 등록신청·심사·교육·평가 절차 안내. 2027 자격 평가 날짜는 이 공고에서 확인되지 않음."),
    ("NP:기업재난관리사", "bcdm_company_disaster_2026", "아직 확인 못함", "기업재해경감협회 최신 접수표는 2026년 제51회 실무·제19회 인증 시험(11월 21일)과 12월 14일 결과만 표시. 결과일을 다음 시험일로 취급하지 않음."),
    ("NP:방재전문인력", "bcdm_disaster_specialist_2026", "아직 확인 못함", "협회 2026년 제66회 시험은 12월 5일, 미래 2027 시험 날짜는 게시되지 않음."),
    ("NP:문화예술교육사", "arte_arts_educator_process", "공통 시험일 없음", "문화예술교육진흥원은 교육과정 이수와 자격교부 심사로 안내. 접수·심사 일정은 전국 공통 자격시험일이 아님."),
    ("NP:박물관·미술관학예사", "museum_curator_process", "아직 확인 못함", "국립중앙박물관 자격심의·경력인정 절차. 별도의 QN:S:9659 박물관및미술관준학예사 2027 시험 날짜는 준학예사 등급에만 해당하므로 전체 학예사 행에 복사하지 않음."),
    ("NP:상수도관망시설운영관리사", "kwwa_pipe_manager_2026_30", "아직 확인 못함", "협회 제30회 이수평가는 2026년 12월 5일 이미 시행, 합격자 발표 12월 21일. 이 날짜는 DB에 있음. 2027 평가 날짜 미확인."),
    ("NP:환경교육사", "keep_environment_educator_2026", "아직 확인 못함", "국가환경교육센터 실기평가 목록의 최신 확인 회차는 2026년 3급 12월 5일까지. 2027 평가 날짜 미확인."),
    ("NP:자동차운전면허", "koroad_driver_exam_booking", "공통 시험일 없음", "한국도로교통공단 공식 예약 화면은 응시 종별·과목과 시험장을 선택한 뒤 날짜를 보여주는 방식. 전국 공통 단일 시험일 없음."),
    ("NP:기상면허", "kma_weather_licence_process", "공통 시험일 없음", "기상청의 기상예보사·기상감정사 면허는 기존 기사 자격·경력·교육 서류로 신청하는 절차이며 자체 일괄 자격시험이 없음."),
    ("NP:직업능력개발훈련교사", "moel_vocational_teacher_process", "공통 시험일 없음", "고용노동부는 경력·학력·자격·훈련과정 이수증 등 요건을 증빙해 자격증 발급을 신청하도록 안내. 전국 공통 자격시험일 없음."),
)


def fetch(item: tuple[str, str]) -> dict:
    key, url = item
    if key == "kwwa_pipe_manager_2026_30":
        data = REUSE.read_bytes()
        access = "reused_official_snapshot_due_to_tls_certificate_chain_error"
        status = 200
    else:
        response = requests.get(url, timeout=35, headers={"User-Agent": "Mozilla/5.0"})
        response.raise_for_status()
        data = response.content
        url = response.url
        access = "retrieved"
        status = response.status_code
    path = RAW / f"{key}.html"
    path.write_bytes(data)
    visible = " ".join(BeautifulSoup(data, "html.parser").stripped_strings)
    assert len(visible) > 300, (key, len(visible))
    return {
        "key": key, "url": url, "path": path.relative_to(ROOT).as_posix(),
        "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data),
        "http_status": status, "access": access,
        "visible_2027_occurrences": visible.count("2027"),
    }


def capture() -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=5) as pool:
        sources = list(pool.map(fetch, SOURCES.items()))
    with sqlite3.connect(f"file:{ROOT / 'catalog.sqlite3'}?mode=ro", uri=True) as db:
        targets = []
        for qid, source, status, note in TARGETS:
            row = db.execute(
                "SELECT q.name,q.grade,q.family,q.managing_body,COUNT(e.id),"
                "SUM(CASE WHEN COALESCE(e.exam_end,e.exam_start)>=? THEN 1 ELSE 0 END) "
                "FROM qualification q LEFT JOIN exam_event e ON e.qualification_id=q.id "
                "WHERE q.id=? GROUP BY q.id", ("2026-12-06", qid),
            ).fetchone()
            assert row and row[2] == "national_professional" and row[5] == 0, (qid, row)
            targets.append({
                "qualification_id": qid, "name": row[0], "grade": row[1],
                "family": row[2], "managing_body_at_audit": row[3],
                "saved_events": row[4], "future_or_ongoing_events": row[5],
                "primary_source": source, "recommended_ui_status": status,
                "evidence_and_scope": note,
            })
        separate_jun_curator = db.execute(
            "SELECT q.name,COUNT(e.id),MIN(CASE WHEN COALESCE(e.exam_end,e.exam_start)>=? THEN e.exam_start END) "
            "FROM qualification q LEFT JOIN exam_event e ON e.qualification_id=q.id "
            "WHERE q.id=? GROUP BY q.id", ("2026-12-06", "QN:S:9659"),
        ).fetchone()
        assert separate_jun_curator and separate_jun_curator[2] == "2027-11-13"
    AUDIT.write_text(json.dumps({
        "captured_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "as_of_date": "2026-12-06",
        "decision": "No new future exam_event. Four rows have qualification issuance or venue-booked testing without a single nationwide exam date. Six remain unverified: five reviewed official pages show only 2026 exams/assessments, and the aggregate curator row includes a separate junior-grade Q-Net exam in 2027.",
        "separate_qnet_junior_curator": ["QN:S:9659", *separate_jun_curator],
        "kwwa_raw_reuse_reason": "Direct Python HTTPS fetch failed certificate chain validation; reused prior exact official HTML snapshot stored in the project, with hash. Search crawler independently returned the same official notice.",
        "scope_limit": "A page showing 2026 only is not proof no other official announcement exists. A grade-specific Q-Net event does not apply to every curator grade. Keep those six rows unverified.",
        "sources": sources, "targets": targets, "shared_database_written": False,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    verify()


def verify() -> None:
    audit = json.loads(AUDIT.read_text(encoding="utf-8"))
    assert len(audit["sources"]) == len(audit["targets"]) == 10
    assert len({t["qualification_id"] for t in audit["targets"]}) == 10
    for source in audit["sources"]:
        data = (ROOT / source["path"]).read_bytes()
        assert hashlib.sha256(data).hexdigest() == source["sha256"]
        assert len(data) == source["bytes"]
        visible = " ".join(BeautifulSoup(data, "html.parser").stripped_strings)
        assert visible.count("2027") == source["visible_2027_occurrences"]
        assert source["visible_2027_occurrences"] == 0, source["key"]
    assert all(t["future_or_ongoing_events"] == 0 for t in audit["targets"])


if __name__ == "__main__":
    if sys.argv[1:] == ["--verify"]:
        verify()
    elif len(sys.argv) == 1:
        capture()
    else:
        raise SystemExit("usage: audit_twelfth_ten_national_public_2027_recheck_20261206_agent.py [--verify]")
