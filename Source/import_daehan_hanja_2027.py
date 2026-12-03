"""Import the official 2027 대한검정회 한자급수자격검정 calendar."""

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
SNAPSHOT = ROOT / "raw" / "hanja_daehan_2027_info01_20261201.html"
AUDIT = ROOT / "audit_daehan_hanja_2027_20261201.json"
SOURCE_ID = "daehan-hanja-2027-official-calendar"
SOURCE_URL = "https://www.hanja.ne.kr/info/info01.asp"
EXPECTED_SHA256 = "dcfc321d9c8fffdde8dbeb37606cfc1e23b01ec4fa87c4b17c45aedeff5b6a47"
QUALIFICATION_ID = "P:2008-0255"
QUALIFICATION_NAME = "한자급수자격검정"
ISSUER = "사단법인 대한민국한자교육연구회ㆍ대한검정회"
EXPECTED_GRADES = "사범,1급,준1급,2급,준2급,3급,준3급,4급,준4급,5급,준5급,6급,7급,8급,대사범"
DATE_RE = re.compile(r"(?:(2027)\.)?(\d{2})\.(\d{2})\(([월화수목금토일])\)")
WEEKDAYS = "월화수목금토일"


def parse_day(year: int, month: int, day: int, weekday: str) -> str:
    value = date(year, month, day)
    if WEEKDAYS[value.weekday()] != weekday:
        raise ValueError(f"Date and weekday disagree: {year}-{month}-{day} ({weekday})")
    return value.isoformat()


def dates(raw: str, count: int) -> list[str]:
    parts = DATE_RE.findall(raw)
    if len(parts) != count:
        raise ValueError(f"Expected {count} dates in {raw!r}")
    return [parse_day(2027, int(month), int(day), weekday)
            for _, month, day, weekday in parts]


def official_rows() -> list[dict]:
    raw = SNAPSHOT.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED_SHA256:
        raise ValueError("Official 대한검정회 HTML changed; review the new snapshot")
    page = BeautifulSoup(raw, "html.parser")
    text = page.get_text(" ", strip=True)
    if "2008-0255" not in text or "2027년도 한자급수자격검정시험 시행일정" not in text:
        raise ValueError("Expected issuer, PQI registration and 2027 calendar are missing")
    tables = [table for table in page.find_all("table")
              if "제114회" in table.get_text(" ", strip=True)
              and "제117회" in table.get_text(" ", strip=True)]
    if len(tables) != 1:
        raise ValueError("Expected one 2027 official schedule table")
    entries = []
    for tr in tables[0].find_all("tr"):
        cells = [cell.get_text(" ", strip=True) for cell in tr.find_all(["td", "th"])]
        if len(cells) != 7 or not re.fullmatch(r"제11[4-7]회", cells[0]):
            continue
        number = int(re.search(r"\d+", cells[0])[0])
        exam = dates(cells[1], 1)[0]
        registration_start, registration_end = dates(cells[4], 2)
        result = dates(cells[5], 1)[0]
        if (cells[2] != "8급 ~ 대사범" or cells[3] != "오후 1:40"
                or not (registration_start <= registration_end < exam < result)):
            raise ValueError(f"Unexpected 2027 대한검정회 schedule row: {cells}")
        entries.append({
            "round": number, "exam_date": exam, "exam_raw": cells[1],
            "registration_start": registration_start,
            "registration_end": registration_end,
            "registration_raw": cells[4],
            "result_date": result, "result_raw": cells[5],
            "grades_raw": cells[2], "arrival_time_raw": cells[3],
        })
    if [(row["round"], row["exam_date"]) for row in entries] != [
        (114, "2027-02-27"), (115, "2027-05-22"),
        (116, "2027-08-28"), (117, "2027-11-27"),
    ]:
        raise ValueError("Expected rounds 114 through 117 on reviewed dates")
    return entries


def check_catalog(connection: sqlite3.Connection) -> None:
    row = connection.execute(
        "SELECT id,name,grade,managing_body,status,registration_number,family "
        "FROM qualification WHERE id=?", (QUALIFICATION_ID,),
    ).fetchone()
    expected = (
        QUALIFICATION_ID, QUALIFICATION_NAME, EXPECTED_GRADES,
        ISSUER, "등록완료", "2008-0255", "private",
    )
    if row != expected:
        raise ValueError(f"대한검정회 PQI registration changed: {row}")


def make_events(rows: list[dict]) -> list[dict]:
    events = []
    for index, row in enumerate(rows, 1):
        event = empty_event(
            f"{SOURCE_ID}:{row['round']}", SOURCE_ID, index,
            QUALIFICATION_NAME, row,
        )
        event.update(
            source_record_id=f"2027:{row['round']}",
            source_record_url=SOURCE_URL,
            qualification_id=QUALIFICATION_ID,
            qualification_type="민간자격",
            exam_title=f"2027년 제{row['round']}회 한자급수자격검정(8급~대사범)",
            exam_kind="정기시험",
            round_label=f"제{row['round']}회",
            phase="unspecified",
            phase_raw="시험",
            schedule_year="2027",
            schedule_year_basis="official_issuer_html",
            registration_start=row["registration_start"],
            registration_end=row["registration_end"],
            online_registration_raw=row["registration_raw"],
            online_registration_start=row["registration_start"],
            online_registration_end=row["registration_end"],
            exam_date_raw=row["exam_raw"],
            exam_start=row["exam_date"],
            exam_end=row["exam_date"],
            exam_start_time="14:00",
            result_date=row["result_date"],
        )
        events.append(event)
    return events


def import_events(connection: sqlite3.Connection, events: list[dict]) -> None:
    for event in events:
        conflicts = connection.execute(
            "SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=? "
            "AND source_id<>?",
            (QUALIFICATION_ID, event["exam_start"], SOURCE_ID),
        ).fetchall()
        if conflicts:
            raise ValueError(f"Duplicate 대한검정회 event: {conflicts}")
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "대한검정회 2027년도 한자급수자격검정시험 시행일정",
            "provider": "대한검정회",
            "source_url": SOURCE_URL,
            "raw_path": str(SNAPSHOT.relative_to(ROOT)).replace("\\", "/"),
            "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
            "source_modified_at": None,
            "sha256": EXPECTED_SHA256,
            "rows": len(events),
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, events)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    rows = official_rows()
    with sqlite3.connect(args.database, timeout=30) as connection:
        check_catalog(connection)
        events = make_events(rows)
        if args.do_import:
            import_events(connection, events)
    AUDIT.write_text(json.dumps({
        "checked_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "source_url": SOURCE_URL,
        "raw_path": str(SNAPSHOT.relative_to(ROOT)).replace("\\", "/"),
        "raw_sha256": EXPECTED_SHA256,
        "qualification_id": QUALIFICATION_ID,
        "pqi_registration_number": "2008-0255",
        "official_applies_to_grades": "8급 ~ 대사범",
        "official_rounds_imported": len(events),
        "imported": args.do_import,
        "rows": rows,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
