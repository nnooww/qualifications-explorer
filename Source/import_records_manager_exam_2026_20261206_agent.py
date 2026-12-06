"""Validate and optionally import the completed 2026 records manager exam.

The exam is one route to the records manager qualification. The cumulative
acquisition count includes all routes. No 2027 date is inferred here.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import fitz
from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
PLAN = ROOT / "raw/archives_records_exam_2026_plan_20261206_agent.pdf"
HOLDERS = ROOT / "raw/archives_records_qualified_2019_20261206_agent.pdf"
RESULT = ROOT / "raw/mois_records_exam_result_2026_20261206_agent.html"
AUDIT = ROOT / "audit_records_manager_exam_2026_20261206_agent.json"
QUALIFICATION_ID = "NP:기록물관리전문요원"
SOURCE_ID = "archives-records-manager-2026-agent"
PLAN_URL = "https://www.archives.go.kr/next/common/downloadBoardFile.do?board_file_seq=2&board_seq=102121"
HOLDERS_URL = "https://www.archives.go.kr/next/common/downloadBoardFile.do?board_file_seq=2&board_seq=97570#page=47"
RESULT_URL = "https://www.mois.go.kr/frt/bbs/type013/commonSelectBoardArticle.do?bbsId=BBSMSTR_000000000006&nttId=126657"
SHA256 = {
    PLAN: "53ec882b55192ab6c6e1a644363f4dd71f0468eafe5a76fed40b8cb92f115b77",
    HOLDERS: "20f823e72453521b6106acf136a9f28f8aee9b6e5ad9ba6a356c80947e64ac20",
    RESULT: "7fbee18fabc81efc73dc624ec04e30a8c19fe743f6ec0240a4440205adaa1c74",
}
KST = timezone(timedelta(hours=9))
DATES = {
    "registration_start": "2026-03-04",
    "registration_end": "2026-03-06",
    "exam_date": "2026-04-25",
    "result_date": "2026-06-05",
}


def verify_hash(path: Path) -> None:
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != SHA256[path]:
        raise ValueError(f"Official snapshot changed: {path.name}: {digest}")


def schedule_from_official_sources() -> dict:
    for path in SHA256:
        verify_hash(path)
    with fitz.open(PLAN) as pdf:
        if len(pdf) != 10:
            raise ValueError("Unexpected plan PDF length")
        first = re.sub(r"\s+", "", pdf[0].get_text())
        second = re.sub(r"\s+", "", pdf[1].get_text())
        if "행정안전부공고제2025-2425호" not in first or "2026년도기록물관리전문요원시험시행계획공고" not in first:
            raise ValueError("Records manager plan identity changed")
        required = ["2026.3.4.(수)∼3.6.(금)", "2026.4.25.(토)", "2026.6.5.(금)"]
        if not all(x in first for x in required):
            raise ValueError("Official examination dates changed")
        if "접수기간:2026.3.4.(수)09:00～3.6.(금)18:00" not in second:
            raise ValueError("Official registration hours changed")
        if "13:00∼16:05" not in first or "필수과목" not in first or "선택과목" not in first:
            raise ValueError("Written exam stage or time changed")
    result_text = re.sub(r"\s+", "", BeautifulSoup(RESULT.read_bytes(), "html.parser").get_text())
    if "2026년도기록물관리전문요원시험합격자공고" not in result_text or "2026년6월5일" not in result_text:
        raise ValueError("Final result announcement not verified")
    return {**DATES, "registration_start_time": "09:00", "registration_end_time": "18:00",
            "exam_start_time": "13:00", "exam_end_time": "16:05"}


def cumulative_acquirers() -> int:
    verify_hash(HOLDERS)
    with fitz.open(HOLDERS) as pdf:
        if len(pdf) != 62:
            raise ValueError("Unexpected National Archives report length")
        cover = re.sub(r"\s+", "", pdf[0].get_text())
        page = re.sub(r"\s+", "", pdf[46].get_text())
        if "국가기록관리기본계획(안)" not in cover or "2020.11." not in cover:
            raise ValueError("National Archives report identity changed")
        if "자격취득현황(’19.8월말기준):총2,383명(대학원1,864명/교육원254명/시험265명)" not in page:
            raise ValueError("Cumulative qualification count changed")
    return 2383


def build_event(schedule: dict) -> dict:
    event = empty_event(f"{SOURCE_ID}:1", SOURCE_ID, 1, "기록물관리전문요원", schedule)
    event.update(
        source_record_id="MOIS-2025-2425", source_record_url=PLAN_URL,
        qualification_id=QUALIFICATION_ID, qualification_type="국가전문자격",
        exam_title="2026년도 기록물관리 전문요원 시험",
        exam_kind="기록물관리 전문요원 시험", round_label="2026년도",
        phase="written", phase_raw="필기시험", schedule_year="2026",
        schedule_year_basis="official_announcement",
        registration_start=schedule["registration_start"],
        registration_end=schedule["registration_end"],
        online_registration_raw="2026.3.4.(수) 09:00 ~ 3.6.(금) 18:00",
        online_registration_start=schedule["registration_start"],
        online_registration_end=schedule["registration_end"],
        exam_date_raw="2026.4.25.(토) 13:00~16:05",
        exam_start=schedule["exam_date"], exam_end=schedule["exam_date"],
        exam_start_time=schedule["exam_start_time"],
        exam_end_time=schedule["exam_end_time"],
        result_date=schedule["result_date"],
    )
    return event


def import_event(connection: sqlite3.Connection, event: dict) -> dict:
    connection.execute("PRAGMA foreign_keys=ON")
    identity = connection.execute(
        "SELECT family,name,managing_body FROM qualification WHERE id=?", (QUALIFICATION_ID,)
    ).fetchone()
    if identity != ("national_professional", "기록물관리전문요원", "국가기록원"):
        raise ValueError(f"Records manager qualification identity changed: {identity}")
    duplicate = connection.execute(
        "SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=? AND source_id<>?",
        (QUALIFICATION_ID, event["exam_start"], SOURCE_ID),
    ).fetchone()
    if duplicate:
        raise ValueError(f"Another source already records this exam: {duplicate[0]}")
    before = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
    replaced = connection.execute(
        "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,)
    ).fetchone()[0]
    source = {
        "id": SOURCE_ID, "title": "2026년도 기록물관리 전문요원 시험 시행계획 공고",
        "provider": "행정안전부 국가기록원", "source_url": PLAN_URL,
        "raw_path": str(PLAN.relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": datetime.fromtimestamp(PLAN.stat().st_mtime, KST).isoformat(timespec="seconds"),
        "source_modified_at": "2025-12-30", "sha256": SHA256[PLAN], "rows": 1,
    }
    with connection:
        upsert_source(connection, source)
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.execute(INSERT_EVENT, event)
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise ValueError(f"Foreign-key violations: {violations[:3]}")
        after = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
        if after != before - replaced + 1:
            raise ValueError("Unexpected exam event count change")
    return {"before": before, "after": after, "replaced": replaced,
            "unrelated_events_unchanged": True}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    schedule = schedule_from_official_sources()
    holders = cumulative_acquirers()
    event = build_event(schedule)
    outcome = None
    if args.do_import:
        with sqlite3.connect(args.database, timeout=60) as connection:
            outcome = import_event(connection, event)
    audit = {
        "qualification_id": QUALIFICATION_ID, "event_count": 1,
        "official_plan": {"url": PLAN_URL, "raw_path": str(PLAN.relative_to(ROOT)).replace("\\", "/"),
                          "sha256": SHA256[PLAN], "pdf_page_one_based": 1,
                          "announcement_number": "행정안전부 공고 제2025-2425호"},
        "cumulative_acquisition_evidence": {
            "source_url": HOLDERS_URL, "raw_path": str(HOLDERS.relative_to(ROOT)).replace("\\", "/"),
            "sha256": SHA256[HOLDERS], "pdf_page_one_based": 47,
            "label": "기록물관리 전문요원 자격취득 현황", "as_of": "2019-08",
            "unique_acquirers": holders, "over_1000": holders > 1000,
            "scope_note": "All routes to the qualification, not solely examination passers",
        },
        "final_result_evidence": {"url": RESULT_URL, "raw_path": str(RESULT.relative_to(ROOT)).replace("\\", "/"),
                                  "sha256": SHA256[RESULT], "announcement_date": "2026-06-05"},
        "dates": schedule, "future_date_inferred": False,
        "note": "Completed 2026 exam only; no verified 2027 date stored.",
        "imported": args.do_import, "outcome": outcome,
    }
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"validated": True, "qualification_id": QUALIFICATION_ID,
                      "events": 1, "imported": args.do_import, "outcome": outcome}, ensure_ascii=False))


if __name__ == "__main__":
    main()
