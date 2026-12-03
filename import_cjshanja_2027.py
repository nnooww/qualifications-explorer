"""Import four 2027 대한민국한자검정시험 dates from its issuing company."""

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
HTML = ROOT / "raw" / "cjshanja_2027.html"
AUDIT = ROOT / "audit_cjshanja_2027.json"
SOURCE_ID = "cjshanja-2027"
SOURCE_URL = "https://www.cjshanja.com/test_sch.php"
EXPECTED_SHA256 = "aac38ac365e48899d7a178639a88027de26de059a8c447aafe2953d5ba904b52"
QUALIFICATION_ID = "P:2019-006694"
DAY = re.compile(r"2027년\s*(\d{1,2})월\s*(\d{1,2})일\s*\(([월화수목금토일])\)")
WEEKDAYS = "월화수목금토일"


def read_days(value: str) -> list[str]:
    days = []
    for month, day, weekday in DAY.findall(value):
        parsed = date(2027, int(month), int(day))
        if WEEKDAYS[parsed.weekday()] != weekday:
            raise ValueError(f"대한민국한자검정시험 weekday mismatch: {value}")
        days.append(parsed.isoformat())
    return days


def official_rows() -> list[dict]:
    raw = HTML.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED_SHA256:
        raise ValueError("대한민국한자검정시험 snapshot changed; review before import")
    page = BeautifulSoup(raw.decode("utf-8"), "html.parser")
    if "대한민국한자검정시험 일정" not in page.get_text(" ", strip=True):
        raise ValueError("Unexpected 대한민국한자검정시험 calendar")
    tables = [table for table in page.find_all("table") if "제30회" in table.get_text()]
    if len(tables) != 1:
        raise ValueError("Expected one official 대한민국한자검정시험 table")
    grid = [[cell.get_text(" ", strip=True) for cell in tr.find_all(["th", "td"])]
            for tr in tables[0].find_all("tr")]
    if grid[0] != ["구분", "접수기간", "시험일시", "합격자발표"]:
        raise ValueError("Unexpected 대한민국한자검정시험 fields")
    rows = []
    for cells in grid[1:]:
        if len(cells) != 4:
            raise ValueError("Incomplete 대한민국한자검정시험 row")
        match = re.fullmatch(r"제(\d+)회", cells[0])
        if not match:
            continue
        number = int(match[1])
        if number not in range(27, 31):
            continue
        reg, exam, result = map(read_days, cells[1:])
        if len(reg) != 2 or len(exam) != 1 or len(result) != 1:
            raise ValueError(f"Incomplete 2027 대한민국한자검정시험 round {number}")
        if not reg[0] <= reg[1] < exam[0] < result[0]:
            raise ValueError(f"Impossible 대한민국한자검정시험 date order for round {number}")
        rows.append({"round": number, "registration_start": reg[0],
                     "registration_end": reg[1], "exam_start": exam[0],
                     "result_date": result[0]})
    rows.sort(key=lambda row: row["round"])
    if [row["round"] for row in rows] != list(range(27, 31)):
        raise ValueError("Expected exact 2027 대한민국한자검정시험 rounds 27-30")
    return rows


def catalog_identity(connection: sqlite3.Connection) -> dict:
    connection.row_factory = sqlite3.Row
    row = connection.execute(
        "SELECT id,name,managing_body,status,registration_number,family FROM qualification WHERE id=?",
        (QUALIFICATION_ID,),
    ).fetchone()
    expected = {
        "id": QUALIFICATION_ID, "name": "대한민국한자검정시험",
        "managing_body": "주식회사 대한민국한자검정시험", "status": "등록완료",
        "registration_number": "2019-006694", "family": "private",
    }
    if row is None or dict(row) != expected:
        raise ValueError(f"대한민국한자검정시험 current PQI identity changed: {dict(row) if row else None}")
    return expected


def build_events(rows: list[dict], identity: dict) -> list[dict]:
    events = []
    for source_row, row in enumerate(rows, 1):
        number = row["round"]
        event = empty_event(f"{SOURCE_ID}:{number}", SOURCE_ID, source_row, identity["name"], row)
        event.update(
            source_record_id=f"round:{number}", source_record_url=SOURCE_URL,
            qualification_id=identity["id"], qualification_type="등록민간자격",
            exam_title=f"2027년 제{number}회 대한민국한자검정시험",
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
        "id": SOURCE_ID, "title": "대한민국한자검정시험 2027년 시험일정",
        "provider": "주식회사 대한민국한자검정시험", "source_url": SOURCE_URL,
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
        "qualification_id": QUALIFICATION_ID, "registration_number": "2019-006694",
        "rounds": rows,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events)}))


if __name__ == "__main__":
    main()
