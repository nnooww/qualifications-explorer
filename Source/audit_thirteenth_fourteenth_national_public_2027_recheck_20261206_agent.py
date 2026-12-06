"""Read-only, source-locked audits for two further national qualification batches."""

from __future__ import annotations

import hashlib
import io
import json
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from bs4 import BeautifulSoup
from pypdf import PdfReader


ROOT = Path(__file__).resolve().parent
AS_OF = "2026-12-06"
SOURCES = {
    "krivet_2025_national_book": "https://www.krivet.re.kr/kor/sub.do?menuSn=12&pstNo=PB0000000699",
    "kcycle_racer_roadmap": "https://kcycle.or.kr/company/trainingcenter/loadmap",
    "kcycle_candidate_32": "https://kcycle.or.kr/customerplaza/notice/26041",
    "kboat_racer_judge": "https://www.kboat.or.kr/guide/about/components",
    "kimft_annual_2026": "https://lems.seaman.or.kr/Lems/LAExamSchedule/selectLAExamScheduleView.do",
    "kimft_home_notice": "https://lems.seaman.or.kr/main.do",
    "kimft_surface_ship": "https://lems.seaman.or.kr/Lems/SurfaceShip/selectSurfaceShipView.do",
    "busan_mof_rescue_crew": "https://busan.mof.go.kr/ko/page.do?menuIdx=4646",
    "ts_aviation_current": "https://main.kotsa.or.kr/portal/contents.do?menuCode=02010200",
    "kuksiwon_herbal_compound": "https://www.kuksiwon.or.kr/subcnt/c_2011/1/view.do?itm_seq=25&seq=7",
    "law_aviation_types_2026": "https://www.law.go.kr/lsLinkCommonInfo.do?lsJoLnkSeq=1030999443",
    "law_herbal_vendor_2026": "https://www.law.go.kr/lsLinkCommonInfo.do?lsJoLnkSeq=1032072495",
    "law_land_replotter": "https://www.law.go.kr/LSW/lsPdfPrint.do?ancYnChk=0&bylChaChk=N&efGubun=Y&efYd=20251001&joAllCheck=Y&joEfOutPutYn=on&lsiSeq=276431&mokChaChk=N",
    "forest_wood_home": "https://winz.forest.go.kr/usr/main.do",
    "forest_education_route": "https://edu.forest.go.kr/contentViewer.do?cntnsId=46&menuId=007001",
}

# id, source keys, proposed status, precise interpretation of current source
THIRTEENTH = (
    ("NP:경주선수", ("kcycle_racer_roadmap", "kcycle_candidate_32", "kboat_racer_judge"),
     "아직 확인 못함", "경륜·경정은 후보생 선발 뒤 교육을 수료하고 별도 선수 등록 자격시험을 치른다. 2026년 제32기 경륜 후보생 선발을 선수 자격시험으로 취급하지 않음. 새 자격시험일 확인 못함."),
    ("NP:경주심판", ("kboat_racer_judge",),
     "아직 확인 못함", "경정은 심판양성교육 뒤 심판 등록시험을 치른다. 공식 안내에 다음 등록시험 날짜가 없음."),
    ("NP:고속구조정조종사", ("busan_mof_rescue_crew",),
     "공통 시험일 없음", "부산지방해양수산청 안내상 구명정 자격과 고속구조정 교육과정 이수로 자격증을 신청. 교육일은 별도 전국 자격시험일이 아님."),
    ("NP:구명정조종사", ("busan_mof_rescue_crew",),
     "공통 시험일 없음", "부산지방해양수산청 안내상 승무경력 또는 구명정 교육과 승무경력으로 자격증을 신청. 독립된 전국 공통 자격시험일을 공고하지 않음."),
    ("NP:산지경매사", ("kimft_annual_2026",),
     "아직 확인 못함", "한국해양수산연수원 2026 연간일정의 산지경매사 표는 일자가 비어 있음. 2027 공고도 확인되지 않아 미래 시험일 미입력."),
    ("NP:선박조리사", ("kimft_annual_2026", "kimft_home_notice"),
     "아직 확인 못함", "2026 선박조리사 일정과 합격공고만 확인. 2027 자격시험일은 해당 공식 자료에 없음."),
    ("NP:수면비행선박조종사", ("kimft_annual_2026", "kimft_surface_ship"),
     "아직 확인 못함", "해기사 연간일정은 해당 직종을 상시 CBT 시험 대상으로 구분하나 2027 회차별 대상과 날짜는 확인되지 않음."),
    ("NP:운항사", ("kimft_annual_2026",),
     "아직 확인 못함", "해기사 정기·상시면접 대상에 운항사가 포함된다. 현재 연간표는 2026년까지이고 2027 확정 회차는 확인되지 않음."),
    ("NP:의료관리자", ("kimft_annual_2026",),
     "아직 확인 못함", "의료관리자 2026년 연간 필기시험은 11월 14일까지. 공식 연간표에 2027 날짜가 없음."),
    ("NP:전자기관사", ("kimft_annual_2026",),
     "아직 확인 못함", "해기사 직종에는 해당하나 2026 연간표의 개별 회차 시행대상은 공고마다 다름. 전 직종 공통 날짜를 전자기관사 일정으로 복사하지 않음."),
)

FOURTEENTH = (
    ("NP:부조종사", ("krivet_2025_national_book", "ts_aviation_current", "law_aviation_types_2026"),
     "아직 확인 못함", "2025 KRIVET 정보집은 현재 미시행이라 하나 2026 현행 항공안전법과 TS 안내는 부조종사를 자격·응시대상으로 유지. 법적 폐지 아님. 2027 확정 시험일 미확인."),
    ("NP:한약업사", ("krivet_2025_national_book", "law_herbal_vendor_2026"),
     "아직 확인 못함", "KRIVET은 현재 미시행이라고 하며 현행 약사법 제45조는 한약업사 허가를 유지. 법적 폐지와 달라 검색 제외 근거 아님. 다음 시·도 시험 공고 미확인."),
    ("NP:한약조제사", ("krivet_2025_national_book", "kuksiwon_herbal_compound"),
     "아직 확인 못함", "KRIVET은 현재 미시행이라고 하며 국시원 직종 페이지는 한약조제자격 접수·시험·발표 모두 추후공지. 2027 한약사 시험과 다른 자격. 법적 폐지로 단정하지 않음."),
    ("NP:항공기관사", ("krivet_2025_national_book", "law_aviation_types_2026", "ts_aviation_current"),
     "아직 확인 못함", "KRIVET은 현재 미시행이라고 하나 2026 항공안전법 제35조에 자격종류로 남음. TS 일반 안내의 열거에는 없음. 법적 폐지 아님, 2027 자격시험일 미확인."),
    ("NP:항공사", ("krivet_2025_national_book", "law_aviation_types_2026", "ts_aviation_current"),
     "아직 확인 못함", "KRIVET은 현재 미시행이라고 하나 2026 항공안전법 제35조에 자격종류로 남음. 항공사(항공항법사)를 일반 항공사 기업 또는 항공기관사와 혼동하지 않음."),
    ("NP:환지사", ("krivet_2025_national_book", "law_land_replotter"),
     "아직 확인 못함", "KRIVET은 현재 미시행이라고 하나 농어촌정비법 제28조는 환지사 시험을 규정. 법적 폐지 아님, 새 시험 공고 미확인."),
    ("NP:수산물검사관", ("krivet_2025_national_book",),
     "공통 시험일 없음", "KRIVET 정보집은 국립수산물품질관리원 입사 뒤 교육과정을 통해 자격 부여한다고 명시. 공개 모집형 전국 공통 자격시험일과 다름."),
    ("NP:축산물품질평가사", ("krivet_2025_national_book",),
     "공통 시험일 없음", "KRIVET 정보집은 축산물품질평가원 입사 뒤 교육과정을 통해 자격 부여한다고 명시. 공단 채용일을 자격시험일로 표시하지 않음."),
    ("NP:목재교육전문가", ("forest_wood_home",),
     "아직 확인 못함", "목재정보서비스는 제13회 평가시험을 2026년 12월 5일로 공고했다. 2027 양성과정 모집기간(2027년 1월 3일까지)은 자격 평가시험일이 아님."),
    ("NP:산림교육전문가", ("forest_education_route",),
     "공통 시험일 없음", "산림청 숲교육포털은 숲해설가·유아숲지도사·숲길등산지도사의 양성기관별 교육과 평가라고 안내. 기관별 일정이 달라 단일 전국 시험일 없음."),
)

BATCHES = {"thirteenth": THIRTEENTH, "fourteenth": FOURTEENTH}
EXPECTED_MARKERS = {
    "krivet_2025_national_book": ("부조종사", "한약업사", "한약조제사", "항공기관사", "항공사", "환지사",
                                  "수산물검사관", "축산물품질평가사"),
    "kcycle_racer_roadmap": ("선수자격시험",),
    "kboat_racer_judge": ("경정선수", "경정심판"),
    "kimft_annual_2026": ("2026년도", "산지경매사", "선박조리사", "의료관리자"),
    "busan_mof_rescue_crew": ("고속구조정", "구명정"),
    "ts_aviation_current": ("부조종사",),
    "kuksiwon_herbal_compound": ("한약조제자격", "추후공지"),
    "law_aviation_types_2026": ("부조종사", "항공사", "항공기관사"),
    "law_herbal_vendor_2026": ("한약업사",),
    "law_land_replotter": ("환지사", "제28조"),
    "forest_wood_home": ("제13회", "2027년"),
    "forest_education_route": ("양성기관", "평가"),
}
FALSE_POSITIVES = {
    "thirteenth": ["KIMFT home announces a 2027 수산질병관리사 exam, which is a different qualification."],
    "fourteenth": ["2027 목재교육전문가 양성과정 모집 is training enrollment, not the evaluation exam.",
                    "2027 한약사 exam is not 한약조제사/한약조제자격."],
}


def visible_text(data: bytes) -> str:
    if data.startswith(b"%PDF"):
        return " ".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(data)).pages)
    return " ".join(BeautifulSoup(data, "html.parser").stripped_strings)


def fetch_source(item: tuple[str, str], raw_dir: Path) -> dict:
    key, url = item
    response = requests.get(url, timeout=40, headers={"User-Agent": "Mozilla/5.0"})
    response.raise_for_status()
    data = response.content
    assert len(visible_text(data)) > 200, (key, response.url)
    path = raw_dir / f"{key}{'.pdf' if data.startswith(b'%PDF') else '.html'}"
    path.write_bytes(data)
    return {
        "key": key,
        "url": response.url,
        "path": path.relative_to(ROOT).as_posix(),
        "http_status": response.status_code,
        "sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
        "visible_2027_occurrences": visible_text(data).count("2027"),
    }


def capture_batch(name: str, spec: tuple) -> None:
    raw_dir = ROOT / "raw" / f"{name}_ten_national_public_2027_recheck_20261206_agent"
    audit_path = ROOT / f"audit_{name}_ten_national_public_2027_recheck_20261206_agent.json"
    raw_dir.mkdir(parents=True, exist_ok=True)
    keys = {key for _, source_keys, _, _ in spec for key in source_keys}
    with ThreadPoolExecutor(max_workers=5) as pool:
        sources = list(pool.map(lambda item: fetch_source(item, raw_dir),
                                [(key, SOURCES[key]) for key in sorted(keys)]))
    with sqlite3.connect(f"file:{ROOT / 'catalog.sqlite3'}?mode=ro", uri=True) as db:
        targets = []
        for qid, source_keys, status, evidence in spec:
            row = db.execute(
                "SELECT q.name,q.grade,q.family,q.managing_body,COUNT(e.id),"
                "SUM(CASE WHEN COALESCE(e.exam_end,e.exam_start)>=? THEN 1 ELSE 0 END) "
                "FROM qualification q LEFT JOIN exam_event e ON e.qualification_id=q.id "
                "WHERE q.id=? GROUP BY q.id", (AS_OF, qid),
            ).fetchone()
            assert row and row[2] == "national_professional" and row[5] == 0, (qid, row)
            targets.append({
                "qualification_id": qid, "name": row[0], "grade": row[1],
                "family": row[2], "managing_body_at_audit": row[3],
                "saved_events": row[4], "future_or_ongoing_events": row[5],
                "primary_sources": list(source_keys), "recommended_ui_status": status,
                "evidence_and_scope": evidence,
            })
    audit = {
        "captured_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "as_of_date": AS_OF,
        "decision": "No new exact future exam date that applies to one of these qualification rows; no shared DB changes.",
        "scope_limit": "No-date finding is limited to the cited official pages. 2025 KRIVET 'not currently administered' is not proof of legal repeal; current law and agency pages must be considered.",
        "excluded_false_positives": FALSE_POSITIVES[name],
        "sources": sources, "targets": targets, "shared_database_written": False,
    }
    audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    verify_batch(name)


def verify_batch(name: str) -> None:
    audit_path = ROOT / f"audit_{name}_ten_national_public_2027_recheck_20261206_agent.json"
    audit = json.loads(audit_path.read_text(encoding="utf-8"))
    assert len(audit["targets"]) == 10
    assert len({t["qualification_id"] for t in audit["targets"]}) == 10
    source_keys = {source["key"] for source in audit["sources"]}
    for target in audit["targets"]:
        assert set(target["primary_sources"]) <= source_keys
        assert target["future_or_ongoing_events"] == 0
    for source in audit["sources"]:
        data = (ROOT / source["path"]).read_bytes()
        assert hashlib.sha256(data).hexdigest() == source["sha256"]
        assert len(data) == source["bytes"]
        visible = visible_text(data)
        assert visible.count("2027") == source["visible_2027_occurrences"]
        assert all(marker in visible for marker in EXPECTED_MARKERS.get(source["key"], ())), source["key"]


if __name__ == "__main__":
    if sys.argv[1:] == ["--verify"]:
        for name in BATCHES:
            verify_batch(name)
    elif len(sys.argv) == 1:
        for name, spec in BATCHES.items():
            capture_batch(name, spec)
    else:
        raise SystemExit("usage: audit_thirteenth_fourteenth_national_public_2027_recheck_20261206_agent.py [--verify]")
