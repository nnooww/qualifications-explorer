"""Import PCT's remaining published 2026 exam from its official timetable.

The 109th round has written and practical tests on the same day. The result
column spans both rows, so the official 2027-01-08 result applies to each.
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
RAW = ROOT / "raw" / "pct_2026_schedule_20261203.html"
AUDIT = ROOT / "audit_pct_2026_december.json"
SOURCE_ID = "pct-2026-109th"
SOURCE_URL = "https://www.pct.or.kr/sub.html?page=exam_schedule"
SHA256 = "8c7141af0a56512d8b166c3d151cc94dc568a18e377d3ca22269af06ee0da3b8"
QUALIFICATION_ID = "P:2008-0643"
QUALIFICATION_NAME = "PC활용능력평가시험(PCT)"


def official_rows() -> list[dict]:
    raw = RAW.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SHA256:
        raise ValueError("Reviewed PCT official schedule changed")
    soup = BeautifulSoup(raw, "html.parser")
    tables = [table for table in soup.find_all("table")
              if "PC활용능력평가시험(PCT)" in table.get_text(" ", strip=True)]
    if len(tables) != 1:
        raise ValueError("Expected one official PCT timetable")
    rows = tables[0].find_all("tr")
    found = []
    for index, tr in enumerate(rows[:-1]):
        cells = tr.find_all(["th", "td"], recursive=False)
        values = [cell.get_text(" ", strip=True) for cell in cells]
        if not values or not re.fullmatch(r"제\s*109회\s*PC활용능력평가시험\(PCT\)", values[0]):
            continue
        if values != [
            "제 109회 PC활용능력평가시험(PCT)",
            "2026년 11월 16일 ~ 20일", "필기",
            "2026년 12월 19일 (토)", "2027년 1월 8일",
        ]:
            raise ValueError(f"PCT 109th written row changed: {values}")
        practical = [cell.get_text(" ", strip=True)
                     for cell in rows[index + 1].find_all(["th", "td"], recursive=False)]
        if practical != ["실기", "2026년 12월 19일 (토)"]:
            raise ValueError(f"PCT 109th practical row changed: {practical}")
        if any(cells[i].get("rowspan") != "2" for i in (0, 1, 4)):
            raise ValueError("PCT 109th shared registration or result no longer spans both stages")
        for stage, phase in (("필기", "written"), ("실기", "practical")):
            found.append({
                "qualification_id": QUALIFICATION_ID,
                "round": 109,
                "stage": stage,
                "phase": phase,
                "registration_start": "2026-11-16",
                "registration_end": "2026-11-20",
                "exam_date": "2026-12-19",
                "result_date": "2027-01-08",
            })
    if len(found) != 2:
        raise ValueError("Expected exactly two PCT 109th exam stages")
    if date(2026, 12, 19).weekday() != 5 or date(2027, 1, 8).weekday() != 4:
        raise ValueError("PCT announced weekdays disagree with calendar")
    return found


def catalog_identity(connection: sqlite3.Connection) -> None:
    row = connection.execute(
        "SELECT id,name,managing_body,status,registration_number,family "
        "FROM qualification WHERE id=?", (QUALIFICATION_ID,),
    ).fetchone()
    if row != (QUALIFICATION_ID, QUALIFICATION_NAME, "(주)피씨티", "등록완료", "2008-0643", "private"):
        raise ValueError(f"PCT PQI identity changed: {row}")


def build_events(rows: list[dict]) -> list[dict]:
    events = []
    for index, row in enumerate(rows, 1):
        event = empty_event(
            f"{SOURCE_ID}:{row['phase']}", SOURCE_ID, index,
            QUALIFICATION_NAME, row,
        )
        event.update(
            source_record_id=f"2026:109:{row['phase']}",
            source_record_url=SOURCE_URL,
            qualification_id=QUALIFICATION_ID,
            qualification_type="등록민간자격",
            exam_title=f"제109회 {QUALIFICATION_NAME} {row['stage']}",
            exam_kind="정기시험", round_label="제109회",
            phase=row["phase"], phase_raw=row["stage"],
            schedule_year="2026", schedule_year_basis="official_issuer_timetable",
            registration_start=row["registration_start"],
            registration_end=row["registration_end"],
            online_registration_raw=f"{row['registration_start']}~{row['registration_end']}",
            online_registration_start=row["registration_start"],
            online_registration_end=row["registration_end"],
            exam_date_raw=row["exam_date"],
            exam_start=row["exam_date"], exam_end=row["exam_date"],
            result_date=row["result_date"],
        )
        events.append(event)
    return events


def import_events(connection: sqlite3.Connection, events: list[dict]) -> None:
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "2026년 PC활용능력평가시험 제109회 시험일정",
            "provider": "(주)피씨티", "source_url": SOURCE_URL,
            "raw_path": str(RAW.relative_to(ROOT)).replace("\\", "/"),
            "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
            "source_modified_at": None,
            "sha256": SHA256, "rows": len(events),
        })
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
        catalog_identity(connection)
        events = build_events(rows)
        if args.do_import:
            import_events(connection, events)
    args.audit_output.write_text(json.dumps({
        "checked_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "official_source": SOURCE_URL,
        "raw_sha256": SHA256,
        "qualification_id": QUALIFICATION_ID,
        "events": rows,
        "imported": args.do_import,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events)}))


if __name__ == "__main__":
    main()
