"""Import future 2026 KBEA barista written/practical exams from its XLSX notice."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup
from openpyxl import load_workbook

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
SHEET = ROOT / "raw" / "kobea_2026_exam_calendar_20261125.xlsx"
NOTICE = ROOT / "raw" / "kobea_notice_57_20261125.html"
IDENTITY = ROOT / "raw" / "kobea_barista_identity_20261125.html"
AUDIT = ROOT / "audit_kobea_barista_2026.json"
SHEET_SHA = "5860631cd689119850d10eebb3cc533cba471301ac9cffb51a47291c37b8d672"
NOTICE_SHA = "e407acaeed6054d22c0d8497e5b6fcdf45973d46b1c81d4378ec07e77cd21580"
IDENTITY_SHA = "1d39b05e7ee7a09085fd25112139fca90f536b3ee015b1db912e326d41e39efc"
NOTICE_URL = "http://www.kobea.co.kr/bbs/board.php?bo_table=notice&wr_id=57"
DOWNLOAD_URL = "http://www.kobea.co.kr/bbs/download.php?bo_table=notice&wr_id=57&no=0"
IDENTITY_URL = "http://www.kobea.co.kr/bbs/page.php?hid=b001"
SOURCE_ID = "kobea-barista-2026-calendar"
QUALIFICATION_ID = "P:2018-003566"
AS_OF = date(2026, 11, 25)
MONTH_DAY = re.compile(r"(\d{1,2})월\s*(\d{1,2})일")
ROUND = re.compile(r"\s*(\d+)회\s*")


def pinned(path: Path, expected: str) -> bytes:
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"Official raw source changed: {path.name}")
    return data


def date_from_month_day(text: str) -> date:
    match = MONTH_DAY.search(text)
    if not match:
        raise ValueError(f"KBEA calendar date not recognised: {text!r}")
    return date(2026, int(match[1]), int(match[2]))


def registration_period(text: str) -> tuple[date, date]:
    matches = MONTH_DAY.findall(text)
    if len(matches) != 2:
        raise ValueError(f"KBEA application period not recognised: {text!r}")
    start, end = [date(2026, int(month), int(day)) for month, day in matches]
    if start > end:
        raise ValueError(f"KBEA application period reversed: {text!r}")
    return start, end


def validate_identity(connection: sqlite3.Connection) -> dict:
    row = connection.execute(
        "SELECT id,name,grade,managing_body,status,registration_number,family "
        "FROM qualification WHERE id=?", (QUALIFICATION_ID,),
    ).fetchone()
    got = dict(row) if row else None
    expected = {
        "id": QUALIFICATION_ID,
        "name": "바리스타",
        "grade": "1급,2급",
        "managing_body": "한국바리스타교육협회(KBEA)",
        "status": "등록완료",
        "registration_number": "2018-003566",
        "family": "private",
    }
    if got != expected:
        raise ValueError(f"PQI registration or issuer changed: {got!r}")
    text = BeautifulSoup(pinned(IDENTITY, IDENTITY_SHA), "html.parser").get_text(" ", strip=True)
    for marker in ("바리스타", "2018-003566", "한국바리스타교육협회(KBEA)"):
        if marker not in text:
            raise ValueError(f"Issuer qualification page missing {marker!r}")
    notice_text = BeautifulSoup(pinned(NOTICE, NOTICE_SHA), "html.parser").get_text(" ", strip=True)
    for marker in ("2026년 통합필기 및 바리스타 실기시험 일정안내", "2026년실기,필기검정일정표.xlsx"):
        if marker not in notice_text:
            raise ValueError(f"Issuer notice missing {marker!r}")
    return got


def calendar_rows() -> list[dict]:
    pinned(SHEET, SHEET_SHA)
    book = load_workbook(SHEET, read_only=True, data_only=True)
    if book.sheetnames != ["Sheet3"]:
        raise ValueError(f"Unexpected KBEA sheet names: {book.sheetnames!r}")
    sheet = book.active
    if sheet["A1"].value != "2026년도 연간검정 일정표":
        raise ValueError("Unexpected KBEA annual calendar title")
    if [sheet[f"{column}3"].value for column in "ABC"] != ["2급", "1급", "통합필기"]:
        raise ValueError("KBEA grade/phase headers changed")
    rows = []
    for line in range(4, sheet.max_row + 1):
        exam_raw = sheet[f"E{line}"].value
        if not exam_raw or not MONTH_DAY.search(str(exam_raw)):
            continue
        exam_date = date_from_month_day(str(exam_raw))
        if exam_date < AS_OF:
            continue
        application_raw = str(sheet[f"D{line}"].value or "")
        registration_start, registration_end = registration_period(application_raw)
        result_raw = str(sheet[f"F{line}"].value or "")
        result_date = date_from_month_day(result_raw)
        if registration_end >= exam_date or result_date < exam_date:
            raise ValueError(f"KBEA date sequence invalid on row {line}")
        for column, grade, phase in (("A", "2급", "practical"), ("B", "1급", "practical"), ("C", "2급+1급", "written")):
            round_raw = sheet[f"{column}{line}"].value
            if not round_raw:
                continue
            match = ROUND.fullmatch(str(round_raw))
            if not match:
                raise ValueError(f"KBEA round not recognised on {column}{line}: {round_raw!r}")
            rows.append({
                "source_row": line,
                "source_column": column,
                "round_label": f"제{match[1]}회",
                "grade": grade,
                "phase": phase,
                "registration_start": registration_start.isoformat(),
                "registration_end": registration_end.isoformat(),
                "exam_start": exam_date.isoformat(),
                "result_date": result_date.isoformat(),
                "raw_registration": application_raw,
                "raw_exam_date": str(exam_raw),
                "raw_result_date": result_raw,
            })
    if len(rows) != 7:
        raise ValueError(f"Expected 7 future KBEA barista stage/grade events, got {len(rows)}")
    return rows


def event_for(row: dict) -> dict:
    stage = "필기" if row["phase"] == "written" else "실기"
    record_id = f"2026:{row['phase']}:{row['grade']}:{row['round_label']}"
    event = empty_event(f"{SOURCE_ID}:{record_id}", SOURCE_ID, row["source_row"], "바리스타", row)
    event.update(
        source_record_id=record_id,
        source_record_url=NOTICE_URL,
        qualification_id=QUALIFICATION_ID,
        qualification_type="등록민간자격",
        exam_title=f"KBEA 바리스타 {row['grade']} {row['round_label']} {stage}검정",
        exam_kind="자격검정",
        round_label=row["round_label"],
        phase=row["phase"],
        phase_raw=stage,
        schedule_year="2026",
        schedule_year_basis="issuer_annual_calendar_attachment",
        registration_start=row["registration_start"],
        registration_end=row["registration_end"],
        online_registration_raw=row["raw_registration"],
        exam_date_raw=row["raw_exam_date"],
        exam_start=row["exam_start"],
        exam_end=row["exam_start"],
        result_date=row["result_date"],
    )
    return event


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    with sqlite3.connect(args.database, timeout=30) as connection:
        connection.row_factory = sqlite3.Row
        identity = validate_identity(connection)
        rows = calendar_rows()
        if args.do_import:
            source = {
                "id": SOURCE_ID,
                "title": "한국바리스타교육협회 2026년 통합필기 및 실기검정 일정표",
                "provider": "한국바리스타교육협회(KBEA)",
                "source_url": NOTICE_URL,
                "raw_path": str(SHEET.relative_to(ROOT)).replace("\\", "/"),
                "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
                "source_modified_at": "2026-01-07",
                "sha256": SHEET_SHA,
                "rows": len(rows),
            }
            connection.execute("PRAGMA foreign_keys=ON")
            with connection:
                upsert_source(connection, source)
                connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
                connection.executemany(INSERT_EVENT, [event_for(row) for row in rows])
    AUDIT.write_text(json.dumps({
        "checked_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "qualification": identity,
        "notice_url": NOTICE_URL,
        "attachment_url": DOWNLOAD_URL,
        "identity_url": IDENTITY_URL,
        "notice_raw_path": str(NOTICE.relative_to(ROOT)).replace("\\", "/"),
        "attachment_raw_path": str(SHEET.relative_to(ROOT)).replace("\\", "/"),
        "identity_raw_path": str(IDENTITY.relative_to(ROOT)).replace("\\", "/"),
        "notice_sha256": NOTICE_SHA,
        "attachment_sha256": SHEET_SHA,
        "identity_sha256": IDENTITY_SHA,
        "imported": args.do_import,
        "future_exam_events": len(rows),
        "source_note": "Notice says 통합필기 and 바리스타 실기. Spreadsheet C column is 통합필기; A and B are 2급/1급 practical sessions. Practical entry times and exam centers are announced after application closes. Published calendar is subject to center changes.",
        "events": rows,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(rows), "first": min(x["exam_start"] for x in rows), "last": max(x["exam_start"] for x in rows)}))


if __name__ == "__main__":
    main()
