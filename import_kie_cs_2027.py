"""Import KIE's published first 2027 CS Leaders test date."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
HTML = ROOT / "raw" / "kie_cs_leaders_2027_page.html"
AUDIT = ROOT / "audit_kie_cs_2027.json"
SOURCE_ID = "kie-cs-leaders-2027-first"
SOURCE_URL = "https://www.kie.or.kr/kiehomepage/fc/licenceCSLeadersG2?licence=CSLeaders"
EXPECTED_SHA256 = "296a26016242d5a9b4ce01b9f50624573736084a4dd35cfcbfa8a03d6db61363"
QUALIFICATION_ID = "P:2008-0045"


def official_row() -> dict:
    raw = HTML.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED_SHA256:
        raise ValueError("KIE official page changed; recheck dates before importing")
    page = BeautifulSoup(raw, "html.parser")
    if "국가공인 CS Leaders(관리사)" not in page.get_text(" ", strip=True):
        raise ValueError("Expected KIE CS Leaders page")
    rows = []
    for tr in page.find_all("tr"):
        cells = [cell.get_text(" ", strip=True)
                 for cell in tr.find_all(["th", "td"], recursive=False)]
        if cells and cells[0] == "제27-1회":
            rows.append(cells)
    if len(rows) != 1 or len(rows[0]) != 4:
        raise ValueError("Expected one KIE 2027 first-round row")
    _, registration, exam, result = rows[0]
    match = re.fullmatch(
        r"2026년\s*12월\s*(\d{1,2})일\s*~\s*2026년\s*12월\s*(\d{1,2})일",
        registration,
    )
    exam_match = re.fullmatch(r"0?1월\s*(\d{1,2})일", exam)
    result_match = re.fullmatch(r"0?1월\s*(\d{1,2})일", result)
    if not (match and exam_match and result_match):
        raise ValueError("Unexpected KIE 2027 date format")
    registration_start = date(2026, 12, int(match[1])).isoformat()
    registration_end = date(2026, 12, int(match[2])).isoformat()
    exam_day = date(2027, 1, int(exam_match[1]))
    result_day = date(2027, 1, int(result_match[1]))
    if (registration_start, registration_end, exam_day.isoformat(),
            result_day.isoformat()) != (
            "2026-12-21", "2026-12-29", "2027-01-10", "2027-01-15"
    ) or exam_day.weekday() != 6 or result_day.weekday() != 4:
        raise ValueError("KIE 2027 date changed or weekday invalid")
    return {
        "round": "제27-1회", "registration_start": registration_start,
        "registration_end": registration_end, "exam_date": exam_day.isoformat(),
        "result_date": result_day.isoformat(),
    }


def catalog_identity(connection: sqlite3.Connection) -> dict:
    connection.row_factory = sqlite3.Row
    row = connection.execute(
        "SELECT id,name,family,managing_body,status,registration_number,accredited "
        "FROM qualification WHERE id=?", (QUALIFICATION_ID,),
    ).fetchone()
    if row is None:
        raise ValueError("KIE CS Leaders PQI registration missing")
    identity = dict(row)
    if identity != {
        "id": QUALIFICATION_ID, "name": "CS Leaders(관리사)",
        "family": "private", "managing_body": "(사)한국정보평가협회",
        "status": "등록완료", "registration_number": "2008-0045",
        "accredited": "공인",
    }:
        raise ValueError(f"KIE PQI identity changed: {identity}")
    return identity


def build_event(row: dict, identity: dict) -> dict:
    event = empty_event(f"{SOURCE_ID}:1", SOURCE_ID, 1, identity["name"], row)
    event.update(
        source_record_id="CSLeaders:27-1", source_record_url=SOURCE_URL,
        qualification_id=QUALIFICATION_ID, qualification_type="공인민간자격",
        exam_title="CS Leaders(관리사) 제27-1회 시험",
        exam_kind="정기시험", round_label="제27-1회",
        phase="unspecified", phase_raw="시험", schedule_year="2027",
        schedule_year_basis="official_issuer_schedule",
        registration_start=row["registration_start"],
        registration_end=row["registration_end"],
        online_registration_raw=(
            f"{row['registration_start']}~{row['registration_end']}"
        ),
        online_registration_start=row["registration_start"],
        online_registration_end=row["registration_end"],
        exam_date_raw=row["exam_date"],
        exam_start=row["exam_date"], exam_end=row["exam_date"],
        result_date=row["result_date"],
    )
    return event


def import_event(connection: sqlite3.Connection, event: dict) -> None:
    source = {
        "id": SOURCE_ID,
        "title": "한국정보평가협회 CS Leaders(관리사) 제27-1회 시행일정",
        "provider": "한국정보평가협회", "source_url": SOURCE_URL,
        "raw_path": str(HTML.relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "source_modified_at": None,
        "sha256": EXPECTED_SHA256, "rows": 1,
    }
    connection.execute("PRAGMA foreign_keys = ON")
    with connection:
        upsert_source(connection, source)
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.execute(INSERT_EVENT, event)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    row = official_row()
    with sqlite3.connect(args.database, timeout=30) as connection:
        identity = catalog_identity(connection)
        event = build_event(row, identity)
        if args.do_import:
            import_event(connection, event)
    args.audit_output.write_text(json.dumps({
        "source_url": SOURCE_URL, "source_sha256": EXPECTED_SHA256,
        "qualification_id": QUALIFICATION_ID, "row": row,
        "note": "Only the first 2027 round is published on this page.",
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": 1}))


if __name__ == "__main__":
    main()
