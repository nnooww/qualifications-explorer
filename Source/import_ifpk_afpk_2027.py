"""Import the three 2027 AFPK tests from the issuer's official notice."""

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
HTML = ROOT / "raw" / "ifpk_afpk_2027_notice.html"
AUDIT = ROOT / "audit_ifpk_afpk_2027.json"
SOURCE_ID = "ifpk-afpk-2027-notice"
SOURCE_URL = "https://ifpk.org/?data_usn=192666&mnu_usn=67&mode=view&page_no=1"
EXPECTED_SHA256 = "5094b9ce0d224885281adee8cf7aaedff84aa85823c0fc975244554204e14791"
QUALIFICATION_ID = "P:2008-0646"
ISSUER = "사단법인한국재무설계협회"
DATE_RE = re.compile(r"^(2027)\.(\d{2})\.(\d{2})")
PERIOD_RE = re.compile(r"^2027\.(\d{2})\.(\d{2})~(\d{2})\.(\d{2})$")


def full_date(value: str) -> str:
    match = DATE_RE.match(value)
    if not match:
        raise ValueError(f"Unexpected AFPK date: {value!r}")
    return date(*map(int, match.groups())).isoformat()


def official_rows() -> list[dict]:
    raw = HTML.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED_SHA256:
        raise ValueError("AFPK notice snapshot changed; recheck dates before importing")
    page = BeautifulSoup(raw, "html.parser")
    tables = [table for table in page.find_all("table")
              if "2027.03.20" in table.get_text(" ", strip=True)
              and "AFPK" in table.get_text(" ", strip=True)]
    if len(tables) != 1 or "2027년도 AFPK" not in page.get_text(" ", strip=True):
        raise ValueError("Expected one official 2027 AFPK schedule table")
    rows = []
    for tr in tables[0].select("tbody tr"):
        cells = [cell.get_text(" ", strip=True) for cell in tr.find_all(["th", "td"])]
        if cells and cells[0] == "AFPK":
            cells.pop(0)
        if len(cells) != 4:
            raise ValueError(f"Unexpected AFPK schedule row: {cells!r}")
        number = int(cells[0])
        exam = full_date(cells[1])
        period = PERIOD_RE.fullmatch(cells[2])
        if period is None:
            raise ValueError(f"Unexpected AFPK registration period: {cells[2]!r}")
        start_month, start_day, end_month, end_day = map(int, period.groups())
        registration_start = date(2027, start_month, start_day).isoformat()
        registration_end = date(2027, end_month, end_day).isoformat()
        result = full_date(cells[3])
        if not (registration_start < registration_end < exam < result):
            raise ValueError(f"Invalid date order for AFPK round {number}")
        if date.fromisoformat(exam).weekday() != 5:
            raise ValueError(f"AFPK round {number} is not on Saturday")
        rows.append({
            "round": number, "registration_start": registration_start,
            "registration_end": registration_end, "exam_date": exam,
            "result_date": result,
        })
    if [row["round"] for row in rows] != [96, 97, 98]:
        raise ValueError("AFPK notice must contain rounds 96 through 98")
    return rows


def catalog_identity(connection: sqlite3.Connection) -> dict:
    connection.row_factory = sqlite3.Row
    row = connection.execute(
        "SELECT id,name,family,managing_body,status,registration_number "
        "FROM qualification WHERE id=?", (QUALIFICATION_ID,),
    ).fetchone()
    if row is None:
        raise ValueError("AFPK PQI registration is missing")
    identity = dict(row)
    expected = {
        "id": QUALIFICATION_ID, "name": "AFPK(재무설계사)",
        "family": "private", "managing_body": ISSUER,
        "status": "등록완료", "registration_number": "2008-0646",
    }
    if identity != expected:
        raise ValueError(f"AFPK PQI identity changed: {identity}")
    return identity


def build_events(rows: list[dict], identity: dict) -> list[dict]:
    events = []
    for index, row in enumerate(rows, start=1):
        event = empty_event(
            f"{SOURCE_ID}:{row['round']}", SOURCE_ID, index,
            identity["name"], row,
        )
        event.update(
            source_record_id=f"notice:192666:round:{row['round']}",
            source_record_url=SOURCE_URL,
            qualification_id=QUALIFICATION_ID,
            qualification_type="등록민간자격",
            exam_title=f"2027년 AFPK 제{row['round']}회 자격시험",
            exam_kind="정기시험(예정)",
            round_label=f"제{row['round']}회",
            phase="unspecified", phase_raw="시험",
            schedule_year="2027",
            schedule_year_basis="official_tentative_announcement",
            registration_start=row["registration_start"],
            registration_end=row["registration_end"],
            online_registration_raw=(
                f"{row['registration_start']}~{row['registration_end']}"
            ),
            online_registration_start=row["registration_start"],
            online_registration_end=row["registration_end"],
            exam_date_raw=row["exam_date"],
            exam_start=row["exam_date"], exam_end=row["exam_date"],
            exam_start_time="14:00",
            result_date=row["result_date"],
        )
        events.append(event)
    return events


def import_events(connection: sqlite3.Connection, events: list[dict]) -> None:
    source = {
        "id": SOURCE_ID,
        "title": "2027년도 AFPK 자격시험 일정",
        "provider": "한국재무설계협회",
        "source_url": SOURCE_URL,
        "raw_path": str(HTML.relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "source_modified_at": "2026-10-26",
        "sha256": EXPECTED_SHA256,
        "rows": len(events),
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
        "qualification_id": QUALIFICATION_ID,
        "registration_number": identity["registration_number"],
        "tentative": True, "events": rows,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events)}))


if __name__ == "__main__":
    main()
