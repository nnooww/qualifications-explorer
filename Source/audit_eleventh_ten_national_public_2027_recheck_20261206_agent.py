"""Audit ten national credentials against live official examination pages."""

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
RAW = ROOT / "raw" / "eleventh_ten_national_public_2027_recheck_20261206_agent"
AUDIT = ROOT / "audit_eleventh_ten_national_public_2027_recheck_20261206_agent.json"
SOURCES = {
    "kpc_lab_safety_exam": "https://license.kpc.or.kr/nasec/qplus/main.do?qtype=qplus&qcertiCode=LSM",
    "kpc_smart_farming_exam": "https://license.kpc.or.kr/nasec/qplus/main.do?qtype=qplus&qcertiCode=SFM",
    "kpc_korean_sign_exam": "https://license.kpc.or.kr/nasec/qplus/main.do?qtype=qplus&qcertiCode=KSLT",
    "agrohealing_exam_notice": "https://www.agrohealing.go.kr/ps/application/testPblanc.do",
    "kuksiwon_hygienist": "https://www.kuksiwon.or.kr/subcnt/c_2021/1/view.do?seq=7",
    "kuksiwon_health_info": "https://www.kuksiwon.or.kr/subcnt/c_2018/1/view.do?seq=7",
    "kuksiwon_occupational": "https://www.kuksiwon.or.kr/subcnt/c_2015/1/view.do?seq=7",
    "kuksiwon_dental_tech": "https://www.kuksiwon.or.kr/subcnt/c_2016/1/view.do?seq=7",
    "kuksiwon_speech": "https://www.kuksiwon.or.kr/subcnt/c_2024/1/view.do?seq=7",
    "kuksiwon_paramedic": "https://www.kuksiwon.or.kr/subcnt/c_2022/1/view.do?seq=7",
}
TARGETS = (
    ("NP:연구실안전관리사", "kpc_lab_safety_exam", "일정 공개 안됨", "KPC 자격시험 페이지는 '시험일정 없음'으로 표시. 같은 화면의 2027년 자료는 교육훈련 시행계획이며 자격시험 날짜가 아님."),
    ("NP:스마트농업관리사", "kpc_smart_farming_exam", "일정 공개 안됨", "KPC 자격시험 페이지는 '시험일정 없음'으로 표시. 최신 공지에는 2026년 제2회 발급·발표만 있음."),
    ("NP:한국수어교원", "kpc_korean_sign_exam", "일정 공개 안됨", "KPC 한국수어교육능력 검정시험 페이지는 '시험일정 없음'으로 표시. 이 시험은 한국수어교원 2급 취득 경로 중 하나이며 개인 자격심사 날짜와 구별."),
    ("NP:치유농업사", "agrohealing_exam_notice", "아직 확인 못함", "치유농업ON 자격시험 공고 페이지는 2026년 1·2급 공고 자료를 제공. 2027년 회차 날짜는 이 페이지에서 확인되지 않음."),
    ("NP:위생사", "kuksiwon_hygienist", "아직 확인 못함", "국시원 직종별 시험정보의 본 시험일정은 2026년 11월 21일과 12월 9일 발표. 2027 언급은 다른 직종 공지사항."),
    ("NP:보건의료정보관리사", "kuksiwon_health_info", "아직 확인 못함", "국시원 본 시험일정은 2026년 12월 5일 시행, 12월 23일 발표. 2027 언급은 다른 직종 공지사항."),
    ("NP:작업치료사", "kuksiwon_occupational", "아직 확인 못함", "국시원 본 시험일정은 2026년 12월 5일 시행, 12월 23일 발표. 2027 언급은 다른 직종 공지사항."),
    ("NP:치과기공사", "kuksiwon_dental_tech", "아직 확인 못함", "국시원 본 시험일정은 2026년 회차. 2027 언급은 다른 직종 공지사항."),
    ("NP:언어재활사", "kuksiwon_speech", "아직 확인 못함", "국시원 본 시험일정은 2026년 12월 5일 시행, 12월 23일 발표. 2027 언급은 다른 직종 공지사항."),
    ("NP:응급구조사", "kuksiwon_paramedic", "아직 확인 못함", "국시원 본 시험일정은 2026년 1·2급 실기 및 필기. 2027 언급은 다른 직종 공지사항."),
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
    if key.startswith("kpc_"):
        assert "시험일정안내 시험일정 없음" in visible, key
    if key.startswith("kuksiwon_"):
        main_schedule = visible[visible.find("시험시행"):visible.find("공지사항", visible.find("시험시행"))]
        assert "2026" in main_schedule and "2027" not in main_schedule, key
    return {
        "key": key, "url": response.url, "path": path.relative_to(ROOT).as_posix(),
        "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data),
        "http_status": response.status_code,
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
    AUDIT.write_text(json.dumps({
        "captured_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "as_of_date": "2026-12-06",
        "decision": "No new future exam event. Three KPC exam pages explicitly show no scheduled exam; one agriculture page and six Kuksiwon role pages show 2026 dates only.",
        "kpc_training_not_exam": "The 2027 research-lab safety training notice is a post-qualification education plan, not a 2027 certificate examination.",
        "scope_limit": "Some Kuksiwon role pages link general 2027 announcements for other occupations; no future date was attributed to the reviewed exact qualifications.",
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
        key = source["key"]
        if key.startswith("kpc_"):
            assert "시험일정안내 시험일정 없음" in visible
        if key.startswith("kuksiwon_"):
            main = visible[visible.find("시험시행"):visible.find("공지사항", visible.find("시험시행"))]
            assert "2026" in main and "2027" not in main, key
    assert all(t["future_or_ongoing_events"] == 0 for t in audit["targets"])


if __name__ == "__main__":
    if sys.argv[1:] == ["--verify"]:
        verify()
    elif len(sys.argv) == 1:
        capture()
    else:
        raise SystemExit("usage: audit_eleventh_ten_national_public_2027_recheck_20261206_agent.py [--verify]")
