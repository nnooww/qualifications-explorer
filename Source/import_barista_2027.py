"""Import the Korean Coffee Association's official 2027 barista calendars.

The issuer publishes separate grade 1 and 2 tables. The 2027 tables include
the early 2028 spillover rounds, which are retained because they are explicit.
Only actual written/practical exams become events; special tracks that waive
the written exam do not create fictitious written sittings.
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
AUDIT = ROOT / "audit_barista_2027.json"
QUALIFICATION_ID = "P:2012-0587"
SOURCE = {
    1: {
        "id": "kca-barista-1-2027", "file": ROOT / "raw" / "barista_1_2027.html",
        "url": "https://www.kca-coffee.org/cms/FrCon/index.do?MENU_ID=1220",
        "sha256": "6bd020677e88fdad77ab8fbd0152458601af162698ff220381464c11b6ec8cb1",
        "first_round": 108,
    },
    2: {
        "id": "kca-barista-2-2027", "file": ROOT / "raw" / "barista_2_2027.html",
        "url": "https://www.kca-coffee.org/cms/FrCon/index.do?MENU_ID=610",
        "sha256": "0dad8f583834cde2769130f8937fa37cec6c307aa663a28dbf79ebe8c1601357",
        "first_round": 145,
    },
}
LABEL = re.compile(r"^(\d+)-(\d+)회\(([12])급\)(필기|실기)\s*(접수|시험|합격자발표)$")
DAY = re.compile(r"^(?:(20)?(2[678])년\s*)?(\d{1,2})/(\d{1,2})\(([월화수목금토일])\)")
WEEKDAYS = "월화수목금토일"


def parse_dates(value: str) -> tuple[str, str]:
    """Read one issuer cell (possibly a date range) and verify its weekdays."""
    clean = value.split(",", 1)[0].strip()
    parts = clean.split("~")
    if len(parts) not in (1, 2):
        raise ValueError(f"Unexpected barista date range: {value}")
    dates: list[date] = []
    for part in parts:
        match = DAY.fullmatch(part.strip())
        if not match:
            raise ValueError(f"Unexpected barista date: {value}")
        year = int("20" + match[2]) if match[2] else (dates[0].year if dates else 2027)
        parsed = date(year, int(match[3]), int(match[4]))
        if WEEKDAYS[parsed.weekday()] != match[5]:
            raise ValueError(f"Barista date weekday mismatch: {value}")
        dates.append(parsed)
    if len(dates) == 2 and dates[1] < dates[0]:
        dates[1] = dates[1].replace(year=dates[1].year + 1)
    if len(dates) == 2 and (dates[1] - dates[0]).days > 4:
        raise ValueError(f"Unexpectedly long barista date range: {value}")
    return dates[0].isoformat(), dates[-1].isoformat()


def official_rows(grade: int) -> list[dict]:
    spec = SOURCE[grade]
    raw = spec["file"].read_bytes()
    if hashlib.sha256(raw).hexdigest() != spec["sha256"]:
        raise ValueError(f"Barista grade {grade} official page changed; review before import")
    page = BeautifulSoup(raw.decode("utf-8"), "html.parser")
    tables = [table for table in page.find_all("table")
              if f"2027년 바리스타 {grade}급 검정시험 일정 표" in table.get_text(" ", strip=True)]
    if len(tables) != 1:
        raise ValueError(f"Expected one 2027 barista grade {grade} calendar")
    cells_by_row = [[cell.get_text(" ", strip=True) for cell in tr.find_all(["th", "td"])]
                    for tr in tables[0].find_all("tr")]
    records: dict[tuple[int, int, str], dict] = {}
    for cells in cells_by_row:
        for index, text in enumerate(cells[:-1]):
            match = LABEL.fullmatch(text)
            if not match:
                continue
            round_number, variant, found_grade = map(int, match.group(1, 2, 3))
            if found_grade != grade:
                raise ValueError("Mixed barista grades in one calendar")
            stage, action = match.group(4, 5)
            start, end = parse_dates(cells[index + 1])
            key = (round_number, variant, stage)
            record = records.setdefault(key, {"round": round_number, "variant": variant,
                                              "grade": grade, "stage": stage})
            if action in record:
                raise ValueError(f"Duplicate barista {action} for {key}")
            record[action] = (start, end)
    exam_rows = [record for record in records.values() if "시험" in record]
    first = spec["first_round"]
    if len(exam_rows) != 27 or sorted({row["round"] for row in exam_rows}) != list(range(first, first + 9)):
        raise ValueError(f"Barista grade {grade} exam count/rounds changed")
    for row in exam_rows:
        if "접수" not in row or "합격자발표" not in row:
            raise ValueError(f"Missing barista registration/result for {row}")
        if not row["접수"][0] <= row["접수"][1] < row["시험"][0] <= row["시험"][1] < row["합격자발표"][0]:
            raise ValueError(f"Impossible barista date order for {row}")
    return sorted(exam_rows, key=lambda row: (row["시험"][0], row["round"], row["variant"], row["stage"]))


def catalog_identity(connection: sqlite3.Connection) -> dict:
    connection.row_factory = sqlite3.Row
    row = connection.execute(
        "SELECT id,name,managing_body,status,registration_number,family FROM qualification WHERE id=?",
        (QUALIFICATION_ID,),
    ).fetchone()
    expected = {
        "id": QUALIFICATION_ID, "name": "바리스타",
        "managing_body": "사단법인한국커피협회", "status": "등록완료",
        "registration_number": "2012-0587", "family": "private",
    }
    if row is None or dict(row) != expected:
        raise ValueError(f"Barista current PQI identity changed: {dict(row) if row else None}")
    return expected


def build_events(grade: int, rows: list[dict], identity: dict) -> list[dict]:
    spec = SOURCE[grade]
    events = []
    for source_row, row in enumerate(rows, 1):
        key = f"{row['round']}-{row['variant']}:{row['stage']}"
        event = empty_event(f"{spec['id']}:{key}", spec["id"], source_row, identity["name"], row)
        event.update(
            source_record_id=key, source_record_url=spec["url"],
            qualification_id=identity["id"], qualification_type="등록민간자격",
            exam_title=f"{row['시험'][0][:4]}년 바리스타 {grade}급 {row['round']}-{row['variant']}회 {row['stage']}시험",
            exam_kind="정기시험", round_label=f"제{row['round']}-{row['variant']}회",
            phase="written" if row["stage"] == "필기" else "practical",
            phase_raw=row["stage"], schedule_year=row["시험"][0][:4],
            schedule_year_basis="official_issuer_calendar",
            registration_start=row["접수"][0], registration_end=row["접수"][1],
            online_registration_start=row["접수"][0], online_registration_end=row["접수"][1],
            exam_date_raw=f"{row['시험'][0]}~{row['시험'][1]}",
            exam_start=row["시험"][0], exam_end=row["시험"][1],
            result_date=row["합격자발표"][0],
        )
        events.append(event)
    return events


def import_events(connection: sqlite3.Connection, grade: int, events: list[dict]) -> None:
    spec = SOURCE[grade]
    source = {
        "id": spec["id"], "title": f"2027년 바리스타 {grade}급 검정시험 일정",
        "provider": "사단법인한국커피협회", "source_url": spec["url"],
        "raw_path": str(spec["file"].relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "source_modified_at": None, "sha256": spec["sha256"], "rows": len(events),
    }
    connection.execute("PRAGMA foreign_keys = ON")
    with connection:
        upsert_source(connection, source)
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (spec["id"],))
        connection.executemany(INSERT_EVENT, events)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    rows_by_grade = {grade: official_rows(grade) for grade in SOURCE}
    with sqlite3.connect(args.database, timeout=30) as connection:
        identity = catalog_identity(connection)
        events_by_grade = {grade: build_events(grade, rows, identity)
                           for grade, rows in rows_by_grade.items()}
        if args.do_import:
            for grade, events in events_by_grade.items():
                import_events(connection, grade, events)
    args.audit_output.write_text(json.dumps({
        "qualification_id": QUALIFICATION_ID, "registration_number": "2012-0587",
        "sources": {str(grade): {"url": SOURCE[grade]["url"], "sha256": SOURCE[grade]["sha256"],
                                "events": len(events_by_grade[grade])} for grade in SOURCE},
        "events": [{"id": event["id"], "phase": event["phase"],
                    "exam_start": event["exam_start"], "exam_end": event["exam_end"]}
                   for events in events_by_grade.values() for event in events],
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import,
                      "events_by_grade": {grade: len(events) for grade, events in events_by_grade.items()}}))


if __name__ == "__main__":
    main()
