"""Snapshot ten credentials' official schedule pages and verify their hashes.

No catalog writes. The ten qualification observations are documented in the
companion JSON after reading the snapshots and issuer notice listings.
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
RAW_DIR = ROOT / "raw" / "ten_national_public_2027_recheck_20261206_agent"
AUDIT = ROOT / "audit_ten_national_public_2027_recheck_20261206_agent.json"
SOURCES = {
    "kuksiwon_assistant": "https://www.kuksiwon.or.kr/ss/index.do",
    "kspo_annual": "https://sqms.kspo.or.kr/info/schedPlan.kspo",
    "kspo_notices": "https://sqms.kspo.or.kr/info/noticeList.kspo",
    "kea_energy_assessor": "https://min24.energy.or.kr/nbea/front/conts/103003000.do",
    "kimft_annual": "https://lems.seaman.or.kr/Lems/LAExamSchedule/selectLAExamScheduleView.do",
    "kna_advanced_nurse": "https://exam.koreanursing.or.kr/www/front/exam/schedule.do",
    "kpc_lab_safety": "https://license.kpc.or.kr/nasec/qplus/main.do?qcertiCode=LSM&qtype=qplus",
    "keep_environment": "https://www.keep.go.kr/license/cmmn/wtstPlace/practical/selectList.do",
    "incheon_ged": "https://jci.ice.go.kr/ice/na/ntt/selectNttList.do?bbsId=1776&mi=10988",
}

TARGETS = (
    ("NP:간호조무사", "kuksiwon_assistant", "checked_no_published_2027_date",
     "상시시험 홈페이지의 간호조무사 접수·발표 표와 공지 목록은 2026년까지입니다. 같은 목록의 2027년 요양보호사 공고를 간호조무사에 연결하지 않습니다."),
    ("NP:건강운동관리사", "kspo_annual", "checked_no_published_2027_date",
     "체육지도자 연간일정 화면과 공지 목록은 2026년도이며 2027년 건강운동관리사 날짜를 표시하지 않습니다."),
    ("NP:건축물에너지평가사", "kea_energy_assessor", "checked_no_published_2027_date",
     "한국에너지공단 종목별 일정표는 2026년 제12회 1·2차까지만 표시합니다."),
    ("NP:도선사", "kimft_annual", "checked_no_published_2027_date",
     "해양수산연수원 연간일정표의 도선사 면접·실기는 2026년도만 표시합니다. 도선수습생 전형과 구분했습니다."),
    ("NP:스포츠지도사", "kspo_annual", "checked_no_published_2027_date",
     "체육지도자 연간일정과 공지 목록은 2026년도까지입니다. 스포츠지도사는 등급·종목별 실기와 구술을 별도로 확인해야 합니다."),
    ("NP:전문간호사", "kna_advanced_nurse", "not_confirmed_due_access",
     "대한간호협회 일정 페이지의 직접 수집 연결이 종료되었습니다. 검색 엔진에 남은 2026년도 제23회 표만으로 2027년 미공개를 확정하지 않습니다."),
    ("NP:연구실안전관리사", "kpc_lab_safety", "not_confirmed_due_access",
     "KPC 전용 사이트 직접 수집은 차단 페이지를 반환했습니다. 검색 엔진의 최근 화면은 시험일정 없음과 2027년 합격자 교육훈련 공지를 보여 주나, 교육일을 시험일로 쓰지 않습니다."),
    ("NP:환경교육사", "keep_environment", "checked_no_published_2027_date",
     "공식 실기평가 신청 목록 25건의 최신 시험일은 2026년 12월 5일이며 현재 목록에 2027년 실기평가가 없습니다. 양성기관별 일정을 한 날짜로 만들지 않습니다."),
    ("NP:통신사", "kimft_annual", "checked_no_published_2027_date",
     "해양수산연수원 해기사 연간일정표는 통신사 포함 2026년도 시험만 표시합니다. 전파전자통신기능사와는 별도 자격입니다."),
    ("PUBLIC:ged-high", "incheon_ged", "checked_no_published_2027_date",
     "인천교육청 검정고시 공고 목록에는 2027년 출제 계획만 있으며 2027년 제1회 시행계획·접수·시험 날짜 공고는 없습니다."),
)


def fetch(item: tuple[str, str]) -> dict:
    name, url = item
    try:
        response = requests.get(url, timeout=30)
        raw = response.content
        RAW_DIR.mkdir(parents=True, exist_ok=True)
        path = RAW_DIR / f"{name}.html"
        path.write_bytes(raw)
        text = " ".join(BeautifulSoup(raw.decode(response.encoding or "utf-8", errors="replace"), "html.parser").stripped_strings)
        return {
            "name": name,
            "url": url,
            "raw_path": path.relative_to(ROOT).as_posix(),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "bytes": len(raw),
            "http_status": response.status_code,
            "access": "blocked" if "Web Page Blocked" in text else "retrieved",
            "has_2027_text_anywhere": "2027" in text,
            "has_2026_text_anywhere": "2026" in text,
        }
    except requests.RequestException as exc:
        return {"name": name, "url": url, "access": "fetch_error", "error": str(exc)}


def verify() -> dict:
    audit = json.loads(AUDIT.read_text(encoding="utf-8"))
    assert len(audit["qualifications"]) == 10
    assert len({row["qualification_id"] for row in audit["qualifications"]}) == 10
    for item in audit["official_snapshots"]:
        if "raw_path" not in item:
            continue
        raw = (ROOT / item["raw_path"]).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == item["sha256"]
        assert len(raw) == item["bytes"]
    assert audit["database_written"] is False
    return audit


def capture() -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=5) as pool:
        snapshots = list(pool.map(fetch, SOURCES.items()))
    conn = sqlite3.connect(f"file:{ROOT / 'catalog.sqlite3'}?mode=ro", uri=True)
    qualifications = []
    for identifier, source_name, date_status, evidence in TARGETS:
        row = conn.execute(
            "SELECT q.name, q.family, COUNT(e.id) AS saved_events, "
            "SUM(CASE WHEN e.exam_start >= '2026-12-06' THEN 1 ELSE 0 END) AS future_events "
            "FROM qualification q LEFT JOIN exam_event e ON e.qualification_id=q.id "
            "WHERE q.id=? GROUP BY q.id", (identifier,)
        ).fetchone()
        assert row is not None, identifier
        assert row[3] == 0, f"Future exam already stored: {identifier}"
        qualifications.append({
            "qualification_id": identifier,
            "qualification_name": row[0],
            "family": row[1],
            "saved_events": row[2],
            "future_events": row[3],
            "source_snapshot": source_name,
            "2027_exam_date_status": date_status,
            "evidence_and_scope": evidence,
        })
    conn.close()
    audit = {
        "checked_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "scope": "Ten national-professional or public qualifications lacking an exact future exam date in the local catalog",
        "official_snapshots": snapshots,
        "qualifications": qualifications,
        "new_verified_2027_exam_dates": [],
        "database_written": False,
        "note": "A 2027 mention anywhere on a page does not prove a date for the target qualification.",
    }
    AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(snapshots, ensure_ascii=True))


if __name__ == "__main__":
    if "--verify" in sys.argv:
        verify()
        print(json.dumps({"verified": True, "audit": AUDIT.name}, ensure_ascii=False))
    else:
        capture()
