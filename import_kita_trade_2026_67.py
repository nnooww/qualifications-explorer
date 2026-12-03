"""Import the still-upcoming 67th International Trade Specialist exam.

The Korea International Trade Association's current official page publishes a
single 2026-11-28 first-grade exam. Its second grade has no date on this page.
"""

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
HTML = ROOT / "raw" / "kita_trade_2026_67_notice.html"
AUDIT = ROOT / "audit_kita_trade_2026_67.json"
SOURCE_ID = "kita-trade-2026-67"
SOURCE_URL = "https://newtradecampus.kita.net/outlink/user_certificate_exam1"
EXPECTED_SHA256 = "b022bdbe6ae627ee92b890d55665a0f62c376875ee410f2852ba0a64a0493b06"
QUALIFICATION_ID = "P:2008-0013"
DATE_TIME = re.compile(r"2026\.\s*(\d{1,2})\.\s*(\d{1,2})\([^)]+\)\s*(\d{2}:\d{2})")
TWO_DATES = re.compile(r"(\d{1,2})\.\s*(\d{1,2})\([^)]+\).*?(\d{1,2})\.\s*(\d{1,2})\([^)]+\)")


def official_row() -> dict:
    raw = HTML.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED_SHA256:
        raise ValueError("Official KITA page changed; review dates before importing")
    page = BeautifulSoup(raw, "html.parser")
    headings = [node for node in page.select("h5") if
                node.get_text(" ", strip=True) == "제67회 국제무역사 1급 자격시험 주요 일정"]
    if len(headings) != 1:
        raise ValueError("Expected exactly one official 67th first-grade section")
    table = headings[0].find_next("table", class_="renew_tbl_data")
    if table is None:
        raise ValueError("Official schedule table is missing")
    fields = {}
    for tr in table.select("tr"):
        key = tr.find("th")
        value = tr.find("td")
        if key and value:
            fields[key.get_text(" ", strip=True)] = value.get_text(" ", strip=True)
    exam = DATE_TIME.search(fields.get("시험 일시", ""))
    registration = TWO_DATES.search(fields.get("접수기간 및 방법", ""))
    following = table.find_all_next("p", limit=2)
    result_text = next((p.get_text(" ", strip=True) for p in following
                        if "합격자 발표" in p.get_text(" ", strip=True)), "")
    result = re.search(r"(\d{1,2})\.\s*(\d{1,2})\([^)]+\)", result_text)
    if not exam or not registration or not result:
        raise ValueError("Official exam, registration, or result date is missing")
    exam_day = date(2026, int(exam[1]), int(exam[2]))
    reg_start = date(2026, int(registration[1]), int(registration[2]))
    reg_end = date(2026, int(registration[3]), int(registration[4]))
    result_day = date(2026, int(result[1]), int(result[2]))
    if (exam_day.isoformat() != "2026-11-28" or exam_day.weekday() != 5
            or result_day.isoformat() != "2026-12-04" or result_day.weekday() != 4
            or not (reg_start < reg_end < exam_day < result_day)):
        raise ValueError("KITA dates do not match the reviewed official notice")
    return {
        "round": 67, "grade": "1급",
        "registration_start": reg_start.isoformat(),
        "registration_end": reg_end.isoformat(),
        "exam_date": exam_day.isoformat(),
        "exam_start_time": exam[3],
        "result_date": result_day.isoformat(),
        "result_is_planned": "예정" in result_text,
    }


def catalog_identity(connection: sqlite3.Connection) -> dict:
    connection.row_factory = sqlite3.Row
    row = connection.execute(
        "SELECT id,name,grade,managing_body,status,registration_number,family "
        "FROM qualification WHERE id=?", (QUALIFICATION_ID,),
    ).fetchone()
    if row is None:
        raise ValueError("KITA PQI registration missing")
    identity = dict(row)
    expected = {
        "id": QUALIFICATION_ID, "name": "국제무역사", "grade": "1급,2급",
        "managing_body": "한국무역협회", "status": "등록완료",
        "registration_number": "2008-0013", "family": "private",
    }
    if identity != expected:
        raise ValueError(f"KITA PQI identity changed: {identity}")
    return identity


def build_event(row: dict, identity: dict) -> dict:
    event = empty_event(f"{SOURCE_ID}:first-grade", SOURCE_ID, 1,
                        identity["name"], row)
    event.update(
        source_record_id="2026:67:first-grade",
        source_record_url=SOURCE_URL,
        qualification_id=identity["id"],
        qualification_type="등록민간자격",
        exam_title="제67회 국제무역사 1급 자격시험",
        exam_kind="정기시험",
        round_label="제67회 1급",
        phase="unspecified",
        phase_raw="시험",
        schedule_year="2026",
        schedule_year_basis="official_issuer_announcement",
        registration_start=row["registration_start"],
        registration_end=row["registration_end"],
        online_registration_raw=f"{row['registration_start']}~{row['registration_end']}",
        online_registration_start=row["registration_start"],
        online_registration_end=row["registration_end"],
        exam_date_raw=row["exam_date"],
        exam_start=row["exam_date"],
        exam_end=row["exam_date"],
        exam_start_time=row["exam_start_time"],
        result_date=row["result_date"],
    )
    return event


def import_event(connection: sqlite3.Connection, event: dict) -> None:
    source = {
        "id": SOURCE_ID,
        "title": "제67회 국제무역사 1급 자격시험 안내",
        "provider": "한국무역협회 무역아카데미",
        "source_url": SOURCE_URL,
        "raw_path": str(HTML.relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "source_modified_at": None,
        "sha256": EXPECTED_SHA256,
        "rows": 1,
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
        "source_url": SOURCE_URL,
        "source_sha256": EXPECTED_SHA256,
        "qualification_id": QUALIFICATION_ID,
        "scope": "Only the announced first-grade 67th exam, not second grade",
        "event": row,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": 1,
                      "exam_start": row["exam_date"]}))


if __name__ == "__main__":
    main()
