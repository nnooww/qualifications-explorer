"""Source-locked audit of ten more national qualifications without future events."""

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
RAW = ROOT / "raw" / "ninth_ten_national_public_2027_recheck_20261206_agent"
AUDIT = ROOT / "audit_ninth_ten_national_public_2027_recheck_20261206_agent.json"
SOURCES = {
    "rda_livestock_2026_final": "https://www.rda.go.kr/board/board.do?dataNo=100000812840&mode=view&prgId=nei_ancmttEntry",
    "kuksiwon_nurse_aide_2026": "https://www.kuksiwon.or.kr/subcnt/c_2028/1/view.do?seq=7&itm_seq=26",
    "kspo_health_exercise_2026": "https://sqms.kspo.or.kr/info/schedPlan.kspo?QF_GRADE_CD=HEXM",
    "energy_architect_2026": "https://min24.energy.or.kr/nbea/front/conts/103003000.do",
    "archives_records_2026": "https://www.archives.go.kr/next/newrecordsMngPro/recordsMngProInfo.do",
    "ntok_stage_2026": "https://www.ntok.go.kr/staff/examguide/examschedule",
    "epis_pet_2026": "https://apms.epis.or.kr/pet/home/kor/M114193664/contents.do",
    "ts_bus_exam": "https://main.kotsa.or.kr/portal/contents.do?menuCode=01050200",
    "scourt_scrivener_2026": "https://exam.scourt.go.kr/wex/EXSuperSvl?cmd=ex100.EX100s02Cmd&bbsid=bbs&list=3416&root=103123&parent=0&depth=0&counter=5608&allRow=3293",
    "customs_bonded_2026": "https://www.customs.go.kr/kcs/na/ntt/selectNttInfo.do?bbsId=1364&mi=2895&nttSn=10159866&nttSnUrl=74f6f6742f6801c26f4e542e63ee976a",
}
TARGETS = (
    ("NP:가축인공수정사", "rda_livestock_2026_final", "2026년 최종합격자 공고까지 확인. 2027년 면허시험 날짜는 이 공식 자료에 없음."),
    ("NP:간호조무사", "kuksiwon_nurse_aide_2026", "국시원 직종별 시험정보는 2026년 상·하반기 기간제 시험만 표시. 2027년 일정 미확인."),
    ("NP:건강운동관리사", "kspo_health_exercise_2026", "국민체육진흥공단의 연간일정계획은 2026년도. 2027년 필기·실기 날짜 미확인."),
    ("NP:건축물에너지평가사", "energy_architect_2026", "한국에너지공단의 제12회 일정은 2026년도. 2027년 날짜 미확인."),
    ("NP:기록물관리전문요원", "archives_records_2026", "국가기록원 자격증 시험안내는 2026년도 날짜를 표시. 2027년 날짜 미확인."),
    ("NP:무대예술전문인", "ntok_stage_2026", "국립중앙극장 자격검정 시험일정은 2026년도 제28회. 2027년 제29회 미공개."),
    ("NP:반려동물행동지도사", "epis_pet_2026", "농정원 자격정보시스템은 2026년도 제2·3회 일정만 표시. 2026년 최종합격 전 누적 취득자 1,000명 초과 증빙도 보류."),
    ("NP:버스운전자격", "ts_bus_exam", "교통안전공단은 통합홈페이지에서 날짜·시험장을 확인해 예약하도록 안내. 전국 단일 회차 날짜를 만들 수 없음."),
    ("NP:법무사", "scourt_scrivener_2026", "법원 시험정보에서 2026년도 공고를 확인. 2027년도 공고 날짜 미확인."),
    ("NP:보세사", "customs_bonded_2026", "관세청 2026년도 시험 시행계획 공고 확인. 2027년도 날짜 미확인."),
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
        "key": key, "url": response.url,
        "path": path.relative_to(ROOT).as_posix(),
        "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data),
        "http_status": response.status_code,
        "visible_2026_occurrences": visible.count("2026"),
        "visible_2027_occurrences": visible.count("2027"),
    }


def capture() -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=5) as pool:
        sources = list(pool.map(fetch, SOURCES.items()))
    with sqlite3.connect(f"file:{ROOT / 'catalog.sqlite3'}?mode=ro", uri=True) as db:
        rows = []
        for qid, source, note in TARGETS:
            row = db.execute(
                "SELECT q.name,q.grade,q.family,q.managing_body,COUNT(e.id),"
                "SUM(CASE WHEN COALESCE(e.exam_end,e.exam_start)>=? THEN 1 ELSE 0 END) "
                "FROM qualification q LEFT JOIN exam_event e ON e.qualification_id=q.id "
                "WHERE q.id=? GROUP BY q.id", ("2026-12-06", qid),
            ).fetchone()
            assert row and row[2] == "national_professional" and row[5] == 0, (qid, row)
            rows.append({
                "qualification_id": qid, "name": row[0], "grade": row[1],
                "family": row[2], "managing_body_at_audit": row[3],
                "saved_events": row[4], "future_or_ongoing_events": row[5],
                "primary_source": source, "recommended_ui_status":
                    "공통 시험일 없음" if qid == "NP:버스운전자격" else "아직 확인 못함",
                "evidence_and_scope": note,
            })
    audit = {
        "captured_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "as_of_date": "2026-12-06",
        "decision": "No new future exam_event imported. Nine exact qualifications show only 2026 schedule/notice on reviewed official pages; bus-driver examination uses applicant venue/date reservation.",
        "scope_limit": "Absence of 2027 on these pages is not proof no other official notice exists. Keep unverified status unless broader official notice search confirms absence.",
        "sources": sources, "targets": rows,
        "shared_database_written": False,
    }
    AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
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
        raise SystemExit("usage: audit_ninth_ten_national_public_2027_recheck_20261206_agent.py [--verify]")
