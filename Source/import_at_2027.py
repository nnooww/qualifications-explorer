"""Import the Korean Institute of CPAs' official 2027 AT exam calendar."""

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
HTML = ROOT / "raw" / "at_2027.html"
AUDIT = ROOT / "audit_at_2027.json"
SOURCE_ID = "kicpa-at-2027"
SOURCE_URL = "https://at.kicpa.or.kr/home/main_2027.jsp"
EXPECTED_SHA256 = "3786211b260975427ab5bfe973380ba9ba31fa90fdfa356a4dcd95908ec6e10d"
QUALIFICATION_ID = "P:2013-1188"
DATE = re.compile(r"^(\d{1,2})\.(\d{1,2})\s*\(([월화수목금토일])\)$")
RANGE = re.compile(r"^(\d{1,2})\.(\d{1,2})~\s*(\d{1,2})\.(\d{1,2})$")
WEEKDAYS = "월화수목금토일"


def official_rows() -> list[dict]:
    raw = HTML.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED_SHA256:
        raise ValueError("AT issuer snapshot changed; review before importing")
    page = BeautifulSoup(raw.decode("utf-8"), "html.parser")
    if "2027년 국가공인 AT자격시험일정" not in page.get_text(" ", strip=True):
        raise ValueError("Unexpected AT calendar page")
    tables = [table for table in page.find_all("table") if "제96회" in table.get_text()]
    if len(tables) != 1:
        raise ValueError("Expected one 2027 AT calendar")
    grid = [[cell.get_text(" ", strip=True) for cell in tr.find_all(["th", "td"])]
            for tr in tables[0].find_all("tr")]
    if len(grid) != 6 or any(len(row) != 9 for row in grid):
        raise ValueError("AT calendar does not contain eight complete rounds")
    if grid[0] != ["구분", *[f"제{number}회" for number in range(96, 104)]]:
        raise ValueError("Unexpected AT round labels")
    if [row[0] for row in grid[1:]] != ["원서접수", "사전테스트", "시험일자", "합격자발표", "시험등급"]:
        raise ValueError("Unexpected AT schedule fields")

    rows = []
    for index, number in enumerate(range(96, 104), start=1):
        registration = RANGE.fullmatch(grid[1][index])
        exam = DATE.fullmatch(grid[3][index])
        result = DATE.fullmatch(grid[4][index])
        if not (registration and exam and result):
            raise ValueError(f"Incomplete AT dates for round {number}")
        reg_start = date(2027, int(registration[1]), int(registration[2]))
        reg_end = date(2027, int(registration[3]), int(registration[4]))
        exam_day = date(2027, int(exam[1]), int(exam[2]))
        result_day = date(2027, int(result[1]), int(result[2]))
        if WEEKDAYS[exam_day.weekday()] != exam[3] or WEEKDAYS[result_day.weekday()] != result[3]:
            raise ValueError(f"AT weekday mismatch for round {number}")
        if not reg_start <= reg_end < exam_day < result_day:
            raise ValueError(f"Impossible AT date order for round {number}")
        if grid[5][index] != "FAT 1,2급 TAT 1,2급":
            raise ValueError(f"Unexpected AT grade coverage for round {number}")
        rows.append({
            "round": number,
            "registration_start": reg_start.isoformat(),
            "registration_end": reg_end.isoformat(),
            "exam_start": exam_day.isoformat(),
            "result_date": result_day.isoformat(),
            "grades": grid[5][index],
        })
    return rows


def catalog_identity(connection: sqlite3.Connection) -> dict:
    connection.row_factory = sqlite3.Row
    row = connection.execute(
        "SELECT id,name,managing_body,status,registration_number,family FROM qualification WHERE id=?",
        (QUALIFICATION_ID,),
    ).fetchone()
    expected = {
        "id": QUALIFICATION_ID, "name": "AT(Accounting Technician)",
        "managing_body": "한국공인회계사회", "status": "등록완료",
        "registration_number": "2013-1188", "family": "private",
    }
    if row is None or dict(row) != expected:
        raise ValueError(f"AT current PQI identity changed: {dict(row) if row else None}")
    return expected


def build_events(rows: list[dict], identity: dict) -> list[dict]:
    events = []
    for source_row, row in enumerate(rows, 1):
        number = row["round"]
        event = empty_event(f"{SOURCE_ID}:{number}", SOURCE_ID, source_row, identity["name"], row)
        event.update(
            source_record_id=f"round:{number}", source_record_url=SOURCE_URL,
            qualification_id=identity["id"], qualification_type="공인민간자격",
            exam_title=f"2027년 제{number}회 AT자격시험 (FAT 1,2급, TAT 1,2급)",
            exam_kind="정기시험", round_label=f"제{number}회",
            phase="unspecified", phase_raw="시험",
            schedule_year="2027", schedule_year_basis="official_issuer_calendar",
            registration_start=row["registration_start"], registration_end=row["registration_end"],
            online_registration_start=row["registration_start"],
            online_registration_end=row["registration_end"],
            exam_date_raw=row["exam_start"], exam_start=row["exam_start"],
            exam_end=row["exam_start"], result_date=row["result_date"],
        )
        events.append(event)
    return events


def import_events(connection: sqlite3.Connection, events: list[dict]) -> None:
    source = {
        "id": SOURCE_ID, "title": "2027년 국가공인 AT자격시험일정",
        "provider": "한국공인회계사회", "source_url": SOURCE_URL,
        "raw_path": str(HTML.relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "source_modified_at": None, "sha256": EXPECTED_SHA256, "rows": len(events),
    }
    connection.execute("PRAGMA foreign_keys = ON")
    with connection:
        upsert_source(connection, source)
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, events)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    rows = official_rows()
    with sqlite3.connect(args.database, timeout=30) as connection:
        identity = catalog_identity(connection)
        events = build_events(rows, identity)
        if args.do_import:
            import_events(connection, events)
    args.audit_output.write_text(json.dumps({
        "source_url": SOURCE_URL, "source_sha256": EXPECTED_SHA256,
        "qualification_id": QUALIFICATION_ID, "registration_number": "2013-1188",
        "rounds": rows,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events)}))


if __name__ == "__main__":
    main()
