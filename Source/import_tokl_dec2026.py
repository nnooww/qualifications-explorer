"""Import upcoming official ToKL sittings published on 2026-12-03.

The issuer publishes separate venue/day rows, each with its own registration
window and result day. Rows before the snapshot date are intentionally omitted.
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
RAW = ROOT / "raw" / "tokl_dec2026_schedule_20261203.html"
AUDIT = ROOT / "audit_tokl_dec2026.json"
SOURCE_ID = "tokl-official-sittings-20261203"
SOURCE_URL = "https://www.tokl.or.kr/receipt/schedule"
RAW_SHA256 = "3b252ad82129f65f019c6079d9c72c50d9df5b8cfa0336e3964f06789f4f36dc"
QUALIFICATION_ID = "P:2008-0282"
KST = timezone(timedelta(hours=9))
EXAM_DAY = re.compile(r"^2026년 (\d{1,2})월 (\d{1,2})일 (토요일|일요일)$")
REGISTRATION = re.compile(r"^(\d{4}-\d{2}-\d{2})\s*~\s*(\d{4}-\d{2}-\d{2})$")


def official_rows() -> list[dict]:
    raw = RAW.read_bytes()
    if hashlib.sha256(raw).hexdigest() != RAW_SHA256:
        raise ValueError("Official ToKL schedule changed; review before import")
    page = BeautifulSoup(raw, "html.parser")
    tables = [table for table in page.select("table")
              if "상설 강남센터" in table.get_text(" ", strip=True)
              and "성적 발표" in table.get_text(" ", strip=True)]
    if len(tables) != 1:
        raise ValueError("Expected one official ToKL schedule table")
    rows = []
    for index, tr in enumerate(tables[0].select("tr")[1:], 1):
        cells = [cell.get_text(" ", strip=True)
                 for cell in tr.find_all(["th", "td"], recursive=False)]
        if len(cells) != 5 or cells[1] != "국어능력인증시험":
            raise ValueError(f"Unexpected ToKL schedule row: {cells!r}")
        day_match = EXAM_DAY.fullmatch(cells[2])
        reg_match = REGISTRATION.fullmatch(cells[3])
        if not day_match or not reg_match:
            raise ValueError(f"Unexpected ToKL date format: {cells!r}")
        exam = date(2026, int(day_match[1]), int(day_match[2]))
        if (day_match[3] == "토요일") != (exam.weekday() == 5):
            raise ValueError("ToKL examination weekday changed")
        registration_start, registration_end = reg_match.groups()
        result = date.fromisoformat(cells[4])
        if not registration_start <= registration_end < exam.isoformat() < result.isoformat():
            raise ValueError("ToKL date order is invalid")
        if exam < date(2026, 12, 3):
            continue
        rows.append({
            "source_row": index, "round_label": cells[0],
            "registration_start": registration_start,
            "registration_end": registration_end,
            "exam_date": exam.isoformat(), "result_date": result.isoformat(),
            "exam_start_time": "10:00, 15:00" if "10시,15시" in cells[0] else "10:00",
        })
    if len(rows) != 9 or rows[0]["exam_date"] != "2026-12-27" or rows[-1]["exam_date"] != "2026-12-05":
        raise ValueError("Expected nine upcoming December ToKL rows")
    return rows


def catalog_identity(connection: sqlite3.Connection) -> dict:
    connection.row_factory = sqlite3.Row
    row = connection.execute(
        "SELECT id,name,family,status,managing_body,registration_number,website "
        "FROM qualification WHERE id=?", (QUALIFICATION_ID,),
    ).fetchone()
    if row is None:
        raise ValueError("PQI ToKL qualification missing")
    identity = dict(row)
    if (identity["name"] != "국어능력인증시험"
            or identity["managing_body"] != "재단법인 한국언어문화연구원"
            or identity["registration_number"] != "2008-0282"
            or identity["family"] != "private" or identity["status"] != "등록완료"
            or "tokl.or.kr" not in (identity["website"] or "")):
        raise ValueError(f"ToKL PQI identity changed: {identity}")
    return identity


def build_events(rows: list[dict], identity: dict) -> list[dict]:
    events = []
    for row in rows:
        event = empty_event(
            f"{SOURCE_ID}:{row['source_row']}", SOURCE_ID,
            row["source_row"], identity["name"], row,
        )
        event.update(
            source_record_id=str(row["source_row"]), source_record_url=SOURCE_URL,
            qualification_id=QUALIFICATION_ID, qualification_type="등록민간자격",
            exam_title=f"국어능력인증시험 {row['round_label']}",
            exam_kind="정기 또는 상설 시험", round_label=row["round_label"],
            phase="unspecified", phase_raw="시험",
            schedule_year="2026", schedule_year_basis="official_issuer_schedule_page",
            registration_start=row["registration_start"],
            registration_end=row["registration_end"],
            exam_date_raw=row["exam_date"], exam_start=row["exam_date"],
            exam_end=row["exam_date"], exam_start_time=row["exam_start_time"],
            result_date=row["result_date"],
        )
        events.append(event)
    return events


def import_events(connection: sqlite3.Connection, events: list[dict]) -> None:
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID, "title": "국어능력인증시험 2026년 12월 공식 일정",
            "provider": "국어능력인증시험 공식 사이트", "source_url": SOURCE_URL,
            "raw_path": str(RAW.relative_to(ROOT)).replace("\\", "/"),
            "retrieved_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
            "source_modified_at": None, "sha256": RAW_SHA256,
            "rows": len(events),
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
        identity = catalog_identity(connection)
        events = build_events(rows, identity)
        if args.do_import:
            import_events(connection, events)
    args.audit_output.write_text(json.dumps({
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "source_url": SOURCE_URL, "raw_sha256": RAW_SHA256,
        "qualification_id": QUALIFICATION_ID, "event_count": len(events),
        "events": rows, "imported": args.do_import,
        "scope": "Issuer's nine scheduled sittings from December 5 to 27, 2026; November 29 already past at collection.",
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
