"""Validate and optionally import the completed 2026 clinical dietitian exam.

The qualification is NP:임상영양사. The exam was in April 2026, so this
backfill must never be presented as a future 2027 exam date.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import fitz

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
NOTICE = ROOT / "raw/kidee_clinical_dietitian_exam_2026_20261206_agent.pdf"
HOLDERS = ROOT / "raw/mohw_clinical_dietitian_holders_2017_20261206_agent.pdf"
AUDIT = ROOT / "audit_clinical_dietitian_exam_2026_20261206_agent.json"
SOURCE_ID = "kidee-clinical-dietitian-2026-round15-agent"
QUALIFICATION_ID = "NP:임상영양사"
NOTICE_URL = "https://www.kidee2011.or.kr/board/uploaded/hz_board_notice/17691569161.pdf"
HOLDERS_URL = "https://m.korea.kr/expertWeb/resources/files/data/document_file/2017/2017%EB%85%84%20%EB%B3%B4%EA%B1%B4%EB%B3%B5%EC%A7%80%EB%B6%80%20%EC%A3%BC%EC%9A%94%EC%97%85%EB%AC%B4%20%EC%B0%B8%EA%B3%A0%EC%9E%90%EB%A3%8C.pdf#page=125"
NOTICE_SHA256 = "c3ef1f1db2d836e066afc3b3e2e408bf7dbfc9ee39602b1956ab9ba957f8a7ee"
HOLDERS_SHA256 = "db04c91d216abc10207a383271a2dfd6cd9441f5cd78b0458736d6cbbae50ff9"
KST = timezone(timedelta(hours=9))
EXPECTED_DATES = {
    "registration_start": "2026-03-04", "registration_end": "2026-03-17",
    "exam_date": "2026-04-26", "result_date": "2026-05-15",
}


def verify_hash(path: Path, expected: str) -> None:
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != expected:
        raise ValueError(f"Official PDF snapshot changed: {path.name}: {digest}")


def table_date(row: list[str | None]) -> str:
    if row[2] != "2026.":
        raise ValueError(f"Expected 2026 in the official table: {row}")
    month = re.fullmatch(r"\s*(\d{1,2})\.\s*", row[4] or "")
    day = re.match(r"\s*(\d{1,2})\.?\(", row[5] or "")
    if not month or not day:
        raise ValueError(f"Official table date changed: {row}")
    return date(2026, int(month.group(1)), int(day.group(1))).isoformat()


def schedule_from_notice() -> dict:
    verify_hash(NOTICE, NOTICE_SHA256)
    with fitz.open(NOTICE) as pdf:
        if len(pdf) != 7:
            raise ValueError("Unexpected clinical dietitian notice length")
        first = pdf[0]
        text = re.sub(r"\s+", "", first.get_text())
        if "한국영양교육평가원공고제2026-1호" not in text \
                or "2026년도제15회임상영양사자격시험시행계획공고" not in text:
            raise ValueError("Notice identity changed")
        tables = first.find_tables().tables
        if len(tables) != 1:
            raise ValueError("Expected one schedule table")
        table = tables[0]
        if (table.row_count, table.col_count) != (12, 7):
            raise ValueError("Clinical dietitian schedule table shape changed")
        rows = table.extract()
        if re.sub(r"\s+", "", rows[6][0] or "") != "응시원서접수" \
                or re.sub(r"\s+", "", rows[9][0] or "") != "시험시행" \
                or re.sub(r"\s+", "", rows[11][0] or "") != "합격자발표":
            raise ValueError("Schedule stage labels changed")
        registration_start = table_date(rows[6])
        if rows[7][3] != "~":
            raise ValueError("Registration end row changed")
        end_month = re.fullmatch(r"\s*(\d{1,2})\.\s*", rows[7][4] or "")
        end_day = re.match(r"\s*(\d{1,2})\.\(", rows[7][5] or "")
        if not end_month or not end_day:
            raise ValueError("Registration end date changed")
        registration_end = date(2026, int(end_month.group(1)), int(end_day.group(1))).isoformat()
        dates = {
            "registration_start": registration_start,
            "registration_end": registration_end,
            "exam_date": table_date(rows[9]),
            "result_date": table_date(rows[11]),
        }
        if dates != EXPECTED_DATES or (rows[10][2] or "").strip() != "오후" \
                or (rows[10][4] or "").strip() != "12:" \
                or (rows[10][5] or "").strip() != "30":
            raise ValueError(f"Official dates or exam time changed: {dates}")
        if "필기시험" not in "".join(page.get_text() for page in pdf):
            raise ValueError("Written-exam stage not confirmed")
    return {**dates, "exam_start_time": "12:30",
            "admission_ticket_available_on": "2026-04-20",
            "application_eligibility_review": "2026-02-02~2026-02-13",
            "location": "서울지역 (세부 시험장 별도 공지)"}


def holders_from_ministry() -> int:
    verify_hash(HOLDERS, HOLDERS_SHA256)
    with fitz.open(HOLDERS) as pdf:
        if len(pdf) < 125:
            raise ValueError("Ministry report missing page 125")
        text = re.sub(r"\s+", "", pdf[124].get_text())
    if "직종별임상영양사국가자격소지자수(’17.5.)" not in text \
            or "인원4,154" not in text or "출처：한국영양교육평가원" not in text:
        raise ValueError("Ministry holder count or provenance changed")
    return 4154


def build_event(schedule: dict) -> dict:
    event = empty_event(f"{SOURCE_ID}:1", SOURCE_ID, 1, "임상영양사", schedule)
    event.update(
        source_record_id="KIDEE-2026-1:15", source_record_url=NOTICE_URL,
        qualification_id=QUALIFICATION_ID, qualification_type="국가전문자격",
        exam_title="2026년도 제15회 임상영양사 자격시험",
        exam_kind="임상영양사 자격시험", round_label="제15회",
        phase="written", phase_raw="필기시험", schedule_year="2026",
        schedule_year_basis="official_announcement",
        registration_start=schedule["registration_start"],
        registration_end=schedule["registration_end"],
        online_registration_raw="2026-03-04 ~ 2026-03-17 (응시자격 사전심의 통과자)",
        online_registration_start=schedule["registration_start"],
        online_registration_end=schedule["registration_end"],
        exam_date_raw="2026. 4. 26.(일) 오후 12:30",
        exam_start=schedule["exam_date"], exam_end=schedule["exam_date"],
        exam_start_time=schedule["exam_start_time"],
        exam_location=schedule["location"],
        admission_ticket_available_on=schedule["admission_ticket_available_on"],
        result_date=schedule["result_date"],
    )
    return event


def import_event(connection: sqlite3.Connection, event: dict) -> dict:
    connection.execute("PRAGMA foreign_keys=ON")
    identity = connection.execute(
        "SELECT family,name,managing_body FROM qualification WHERE id=?", (QUALIFICATION_ID,)
    ).fetchone()
    if identity != ("national_professional", "임상영양사", "한국영양교육평가원"):
        raise ValueError(f"Clinical dietitian qualification identity changed: {identity}")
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
        "id": SOURCE_ID, "title": "2026년도 제15회 임상영양사 자격시험 시행계획 공고",
        "provider": "한국영양교육평가원", "source_url": NOTICE_URL,
        "raw_path": str(NOTICE.relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": datetime.fromtimestamp(NOTICE.stat().st_mtime, KST).isoformat(timespec="seconds"),
        "source_modified_at": "2026-01-23", "sha256": NOTICE_SHA256, "rows": 1,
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
    schedule = schedule_from_notice()
    holders = holders_from_ministry()
    event = build_event(schedule)
    outcome = None
    if args.do_import:
        with sqlite3.connect(args.database, timeout=60) as connection:
            outcome = import_event(connection, event)
    audit = {
        "qualification_id": QUALIFICATION_ID,
        "event_count": 1,
        "official_notice": {"url": NOTICE_URL, "raw_path": str(NOTICE.relative_to(ROOT)).replace("\\", "/"),
                            "sha256": NOTICE_SHA256, "pdf_page_one_based": 1,
                            "announcement_number": "한국영양교육평가원 공고 제2026-1호"},
        "cumulative_acquisition_evidence": {
            "source_url": HOLDERS_URL, "raw_path": str(HOLDERS.relative_to(ROOT)).replace("\\", "/"),
            "sha256": HOLDERS_SHA256, "pdf_page_one_based": 125,
            "label": "임상영양사 국가자격소지자 수", "as_of": "2017-05",
            "unique_holders": holders, "over_1000": holders > 1000,
        },
        "dates": schedule,
        "future_date_inferred": False,
        "note": "2026 completed cycle only; no verified 2027 clinical dietitian date stored.",
        "imported": args.do_import, "outcome": outcome,
    }
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"validated": True, "qualification_id": QUALIFICATION_ID,
                      "events": 1, "imported": args.do_import, "outcome": outcome}, ensure_ascii=False))


if __name__ == "__main__":
    main()
