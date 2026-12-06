"""Targeted read-only check for exact future national qualification exams."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

from audit_thirteenth_fourteenth_national_public_2027_recheck_20261206_agent import visible_text


ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw" / "targeted_national_public_2027_recheck_20261206_agent"
AUDIT = ROOT / "audit_targeted_national_public_2027_recheck_20261206_agent.json"
AS_OF = "2026-12-06"
SOURCES = {
    "dapa_2026_defense_manager_exam": "https://www.dapa.go.kr/dapa/doc/selectDoc.do?bbsSeq=443&docSeq=58874&menuSeq=3031",
    "dapa_2027_grade_eligibility": "https://www.dapa.go.kr/eduhome/defense/qualifications.jsp",
    "kidee_2026_clinical_nutrition_exam": "https://www.kidee2011.or.kr/board/uploaded/hz_board_notice/17691569161.pdf",
    "kna_2026_advanced_nursing_exam": "https://professional.hallym.ac.kr/bbs/professional/523/227982/download.do",
    "moj_2026_statement_assistant_training": "https://corrections.go.kr/bbs/moj/184/603872/artclView.do",
    "kreta_railway_qualification_standard": "https://kreta.kr/apply/qualify-standard.php",
    "kimft_2026_maritime_exam": "https://lems.seaman.or.kr/Lems/LAExamSchedule/selectLAExamScheduleView.do",
}
TARGETS = (
    ("NP:국방사업관리사", "dapa_2026_defense_manager_exam", "아직 확인 못함",
     "방위사업청 제8회 2026년 검정은 11월 7일 2·3급 무기체계·정보체계 대상. 2027 1급 개시 가능성과 정확한 2027 시험일은 다른 문제이며, 해당 공고에 미래 날짜 없음."),
    ("NP:임상영양사", "kidee_2026_clinical_nutrition_exam", "아직 확인 못함",
     "한국영양교육평가원 공식 PDF는 2026 제15회 시행계획. 2027 제16회 날짜를 2026 일정으로부터 추정하지 않음."),
    ("NP:전문간호사", "kna_2026_advanced_nursing_exam", "아직 확인 못함",
     "대한간호협회 공식 시험표는 2026 제23회 1차·2차만 게시. 13개 분야 공통 2027 시험일 미확인."),
    ("NP:진술조력인", "moj_2026_statement_assistant_training", "공통 시험일 없음",
     "법무부 공식 공고는 신규 양성교육 대상자 모집과 수료 후 자격 부여 절차. 양성교육 날짜를 전국 공통 자격시험으로 표시하지 않음."),
    ("NP:철도안전전문기술자", "kreta_railway_qualification_standard", "아직 확인 못함",
     "한국전기철도기술협회는 전기철도 분야 교육 수료 시 검정시험 합격 기준을 안내. 전체 철도궤도·철도신호·철도차량 분야까지 같은 날짜로 일반화할 수 없음."),
    ("NP:통신사", "kimft_2026_maritime_exam", "아직 확인 못함",
     "한국해양수산연수원 해기사 2026 정기·상시면접 일정은 통신사 등급/회차별 대상 확인을 요구. 2027 통신사 확정 회차 미확인."),
)
MARKERS = {
    "dapa_2026_defense_manager_exam": ("2026년 제8회", "국방사업관리사", "2026. 11. 7."),
    "dapa_2027_grade_eligibility": ("국방사업관리사", "1급", "2027년"),
    "kidee_2026_clinical_nutrition_exam": ("2026년도 제15회", "임상영양사"),
    "kna_2026_advanced_nursing_exam": ("2026년도 제23회", "전문간호사", "1차시험", "2차시험"),
    "moj_2026_statement_assistant_training": ("진술조력인", "양성교육"),
    "kreta_railway_qualification_standard": ("철도안전전문기술자", "검정시험"),
    "kimft_2026_maritime_exam": ("2026년도", "통신사"),
}


def fetch(item: tuple[str, str]) -> dict:
    key, url = item
    response = requests.get(url, timeout=50, headers={"User-Agent": "Mozilla/5.0"})
    response.raise_for_status()
    data = response.content
    visible = visible_text(data)
    assert len(visible) > 300, (key, response.url)
    assert all(marker in visible for marker in MARKERS[key]), key
    path = RAW / f"{key}{'.pdf' if data.startswith(b'%PDF') else '.html'}"
    path.write_bytes(data)
    return {
        "key": key, "url": response.url, "path": path.relative_to(ROOT).as_posix(),
        "http_status": response.status_code, "sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data), "visible_2027_occurrences": visible.count("2027"),
        "provenance_note": "대한간호협회 작성 공식 공고문의 한림대학교 보관 사본" if key == "kna_2026_advanced_nursing_exam" else None,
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
                "WHERE q.id=? GROUP BY q.id", (AS_OF, qid),
            ).fetchone()
            assert row and row[2] == "national_professional" and row[5] == 0, (qid, row)
            targets.append({
                "qualification_id": qid, "name": row[0], "grade": row[1], "family": row[2],
                "managing_body_at_audit": row[3], "saved_events": row[4],
                "future_or_ongoing_events": row[5], "primary_source": source,
                "recommended_ui_status": status, "evidence_and_scope": note,
                "secondary_sources": ["dapa_2027_grade_eligibility"] if qid == "NP:국방사업관리사" else [],
            })
    AUDIT.write_text(json.dumps({
        "captured_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "as_of_date": AS_OF,
        "decision": "No source-supported exact 2027 exam date for these six rows; no importer and no shared DB changes.",
        "scope_limit": "These pages do not prove no future announcement exists elsewhere. DAPA's 2027 1급 eligibility must not be converted to an exam date. KRETA covers one railway discipline, not the full aggregate.",
        "sources": sources, "targets": targets, "shared_database_written": False,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    verify()


def verify() -> None:
    audit = json.loads(AUDIT.read_text(encoding="utf-8"))
    assert len(audit["targets"]) == 6 and len(audit["sources"]) == 7
    source_keys = {source["key"] for source in audit["sources"]}
    assert {target["primary_source"] for target in audit["targets"]} | {
        extra for target in audit["targets"] for extra in target["secondary_sources"]
    } == source_keys
    for source in audit["sources"]:
        data = (ROOT / source["path"]).read_bytes()
        assert hashlib.sha256(data).hexdigest() == source["sha256"]
        assert len(data) == source["bytes"]
        visible = visible_text(data)
        assert all(marker in visible for marker in MARKERS[source["key"]])
        assert visible.count("2027") == source["visible_2027_occurrences"]
    assert all(target["future_or_ongoing_events"] == 0 for target in audit["targets"])


if __name__ == "__main__":
    if sys.argv[1:] == ["--verify"]:
        verify()
    elif len(sys.argv) == 1:
        capture()
    else:
        raise SystemExit("usage: audit_targeted_national_public_2027_recheck_20261206_agent.py [--verify]")
