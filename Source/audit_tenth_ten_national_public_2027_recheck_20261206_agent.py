"""Read-only official-site audit of ten additional future-empty credentials."""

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
RAW = ROOT / "raw" / "tenth_ten_national_public_2027_recheck_20261206_agent"
AUDIT = ROOT / "audit_tenth_ten_national_public_2027_recheck_20261206_agent.json"
SOURCES = {
    "kidi_2026_insurance_exam_schedule": "https://certi.kidi.or.kr:10443/exam/exam-guide/schedule",
    "keiti_environment_exam_program": "https://www.keiti.re.kr/site/keiti/02/10202020000002018092810.jsp?tabNo=2",
    "qnet_fire_safety_exam": "https://www.q-net.or.kr/man001.do?gId=33&gSite=L",
    "ts_cargo_exam": "https://main.kotsa.or.kr/portal/contents.do?menuCode=01050300",
    "ts_taxi_exam": "https://main.kotsa.or.kr/portal/contents.do?menuCode=01050400",
    "ts_drone_exam": "https://main.kotsa.or.kr/portal/contents.do?menuCode=02020200",
    "seaman_2026_pilot_calendar": "https://lems.seaman.or.kr/Lems/LAExamSchedule/selectLAExamScheduleView.do",
    "kspo_2026_sports_instructor": "https://sqms.kspo.or.kr/info/schedPlan.kspo?QF_GRADE_CD=PSC1",
}
TARGETS = (
    ("NP:보험계리사", "kidi_2026_insurance_exam_schedule", "보험개발원 연간시험일정은 2026년 제49회까지. 2027년 회차 날짜 미확인."),
    ("NP:손해사정사", "kidi_2026_insurance_exam_schedule", "보험개발원 연간시험일정은 2026년 제49회까지. 2027년 회차 날짜 미확인."),
    ("NP:보험중개사", "kidi_2026_insurance_exam_schedule", "보험개발원 연간시험일정은 2026년 제32회까지. 2027년 회차 날짜 미확인."),
    ("NP:환경영향평가사", "keiti_environment_exam_program", "한국환경산업기술원 사업안내에 검정 절차는 있으나 해당 페이지에 2027년 회차 날짜 없음; 별도 검정 포털 추가 확인 필요."),
    ("NP:소방안전교육사", "qnet_fire_safety_exam", "Q-Net 전용 페이지의 2027 숫자는 2026년 제12회 합격자 조회기간 종료와 일반 사전공고 제목. 2027년 이 자격의 시험일은 표시되지 않음."),
    ("NP:화물운송종사자격", "ts_cargo_exam", "교통안전공단은 날짜를 TS국가자격시험 통합홈페이지에서 확인·예약하도록 안내. 자격별 전국 단일 회차 날짜 없음."),
    ("NP:택시운전자격", "ts_taxi_exam", "교통안전공단은 날짜를 TS국가자격시험 통합홈페이지에서 확인·예약하도록 안내. 자격별 전국 단일 회차 날짜 없음."),
    ("NP:초경량비행장치조종자", "ts_drone_exam", "교통안전공단은 학과·실기 증명을 안내하지만 이 사업안내 페이지에는 2027년 세부 시험일이 없음. 학과·실기 및 기종별 일정 추가 확인 필요."),
    ("NP:도선사", "seaman_2026_pilot_calendar", "한국해양수산연수원 연간시험일정표는 2026년도 도선사 일정. 2027년 날짜 미확인; 도선수습생 선발시험과 구별."),
    ("NP:스포츠지도사", "kspo_2026_sports_instructor", "국민체육진흥공단 1급 전문스포츠지도사 연간일정은 2026년도. 전체 스포츠지도사 세부 등급·종목의 2027년 날짜는 별도 확인 필요."),
)


def fetch(item: tuple[str, str]) -> dict:
    key, url = item
    response = requests.get(url, timeout=35, headers={"User-Agent": "Mozilla/5.0"})
    response.raise_for_status()
    data = response.content
    path = RAW / f"{key}.html"
    path.write_bytes(data)
    visible = " ".join(BeautifulSoup(data, "html.parser").stripped_strings)
    assert len(visible) > 300, (key, len(visible))
    return {
        "key": key, "url": response.url, "path": path.relative_to(ROOT).as_posix(),
        "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data),
        "http_status": response.status_code,
        "visible_2026_occurrences": visible.count("2026"),
        "visible_2027_occurrences": visible.count("2027"),
    }


def capture() -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        sources = list(pool.map(fetch, SOURCES.items()))
    with sqlite3.connect(f"file:{ROOT / 'catalog.sqlite3'}?mode=ro", uri=True) as db:
        targets = []
        for qid, source, note in TARGETS:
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
                "primary_source": source,
                "recommended_ui_status": "공통 시험일 없음" if qid in
                    {"NP:화물운송종사자격", "NP:택시운전자격"} else "아직 확인 못함",
                "evidence_and_scope": note,
            })
    AUDIT.write_text(json.dumps({
        "captured_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "as_of_date": "2026-12-06",
        "decision": "No exact future exam dates found in eight official pages covering ten national credentials. No exam_event imported.",
        "scope_limit": "Reviewed pages are not exhaustive official announcement archives. Keep unverified rows distinct from explicitly unpublished schedules.",
        "sources": sources, "targets": targets,
        "shared_database_written": False,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    verify()


def verify() -> None:
    audit = json.loads(AUDIT.read_text(encoding="utf-8"))
    assert len(audit["sources"]) == 8 and len(audit["targets"]) == 10
    assert len({t["qualification_id"] for t in audit["targets"]}) == 10
    for source in audit["sources"]:
        data = (ROOT / source["path"]).read_bytes()
        assert hashlib.sha256(data).hexdigest() == source["sha256"]
        assert len(data) == source["bytes"]
        visible = " ".join(BeautifulSoup(data, "html.parser").stripped_strings)
        assert visible.count("2027") == source["visible_2027_occurrences"]
        if source["key"] != "qnet_fire_safety_exam":
            assert source["visible_2027_occurrences"] == 0, source["key"]
    assert all(t["future_or_ongoing_events"] == 0 for t in audit["targets"])


if __name__ == "__main__":
    if sys.argv[1:] == ["--verify"]:
        verify()
    elif len(sys.argv) == 1:
        capture()
    else:
        raise SystemExit("usage: audit_tenth_ten_national_public_2027_recheck_20261206_agent.py [--verify]")
