"""Import the seven rounds in KLATA's official 2027 writing-test poster.

The seven rows were read from the issuer's pinned PNG. The first row is also
cross-checked against the issuer's HTML exam table. Round 129 spills into 2028.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
HTML = ROOT / "raw" / "klata_2027_notice_20261203.html"
IMAGE = ROOT / "raw" / "klata_2027_calendar_20261203.png"
AUDIT = ROOT / "audit_klata_writing_2027.json"
SOURCE_ID = "klata-writing-2027-annual"
SOURCE_URL = "https://klata.or.kr/board/view?board_article_id=12599"
IMAGE_URL = "https://master.klata.or.kr/cdn/klata/file/381663.png"
SCHEDULE_URL = "https://www.klata.or.kr/test/schedule"
HTML_SHA256 = "33f947e7b1d4e4c99f4325d446996ad8a50a9d7c055b2cbd325338425e2161e7"
IMAGE_SHA256 = "8a61a5ccd606d83e8c718c3f11d3415142a388343e7951a83defbecdbce34a69"
QUALIFICATION_ID = "P:2008-0123"
KST = timezone(timedelta(hours=9))

# Round, registration opening/closing, examination, ticket, result. All seven
# rows are explicit in the issuer poster; there is no extrapolation by pattern.
REVIEWED_ROWS = (
    (123, "2026-12-14", "2027-01-04", "2027-01-16", "2027-01-12", "2027-02-16"),
    (124, "2027-02-15", "2027-03-08", "2027-03-20", "2027-03-16", "2027-04-20"),
    (125, "2027-04-12", "2027-05-04", "2027-05-15", "2027-05-11", "2027-06-15"),
    (126, "2027-06-07", "2027-06-28", "2027-07-10", "2027-07-06", "2027-08-10"),
    (127, "2027-08-02", "2027-08-23", "2027-09-04", "2027-08-31", "2027-10-05"),
    (128, "2027-10-18", "2027-11-08", "2027-11-20", "2027-11-16", "2027-12-21"),
    (129, "2027-12-13", "2028-01-03", "2028-01-15", "2028-01-11", "2028-02-15"),
)


def official_rows() -> list[dict]:
    html = HTML.read_bytes()
    image = IMAGE.read_bytes()
    if hashlib.sha256(html).hexdigest() != HTML_SHA256:
        raise ValueError("KLATA official notice HTML changed")
    if hashlib.sha256(image).hexdigest() != IMAGE_SHA256 or not image.startswith(b"\x89PNG"):
        raise ValueError("KLATA official timetable image changed")
    page = BeautifulSoup(html, "html.parser")
    if "2027년 한국실용글쓰기검정 연간 일정 안내" not in page.get_text(" ", strip=True):
        raise ValueError("KLATA annual notice title changed")
    if not page.find("img", src=lambda src: bool(src) and "381663.png" in src):
        raise ValueError("KLATA annual notice no longer embeds the reviewed poster")
    rows = []
    for round_no, reg_start, reg_end, exam, ticket, result in REVIEWED_ROWS:
        if not (reg_start <= reg_end < exam and ticket < exam < result):
            raise ValueError(f"Impossible KLATA date order in round {round_no}")
        if date.fromisoformat(exam).weekday() != 5:
            raise ValueError(f"KLATA round {round_no} poster says Saturday")
        if date.fromisoformat(result).weekday() != 1 or date.fromisoformat(ticket).weekday() != 1:
            raise ValueError(f"KLATA round {round_no} poster says Tuesday")
        rows.append({
            "round": round_no, "registration_start": reg_start,
            "registration_end": reg_end, "exam_date": exam,
            "ticket_date": ticket, "result_date": result,
        })
    if len(rows) != 7 or [row["round"] for row in rows] != list(range(123, 130)):
        raise ValueError("Expected KLATA rounds 123-129")
    return rows


def catalog_identity(connection: sqlite3.Connection) -> dict:
    connection.row_factory = sqlite3.Row
    row = connection.execute(
        "SELECT id,name,family,status,managing_body,registration_number,accredited "
        "FROM qualification WHERE id=?", (QUALIFICATION_ID,),
    ).fetchone()
    if row is None:
        raise ValueError("PQI KLATA registration missing")
    identity = dict(row)
    if identity != {
        "id": QUALIFICATION_ID, "name": "한국실용글쓰기검정",
        "family": "private", "status": "등록완료",
        "managing_body": "(사)한국국어능력평가협회",
        "registration_number": "2008-0123", "accredited": "부분공인",
    }:
        raise ValueError(f"KLATA PQI identity changed: {identity}")
    return identity


def build_events(rows: list[dict], identity: dict) -> list[dict]:
    events = []
    for line, row in enumerate(rows, 1):
        event = empty_event(
            f"{SOURCE_ID}:{row['round']}", SOURCE_ID, line, identity["name"],
            {**row, "poster_sha256": IMAGE_SHA256},
        )
        event.update(
            source_record_id=str(row["round"]), source_record_url=SOURCE_URL,
            qualification_id=QUALIFICATION_ID, qualification_type="국가공인 민간자격",
            exam_title=f"제{row['round']}회 한국실용글쓰기검정",
            exam_kind="지면 정기시험", round_label=f"제{row['round']}회",
            phase="unspecified", phase_raw="정기시험",
            schedule_year="2027", schedule_year_basis="official_issuer_schedule_image",
            registration_start=row["registration_start"],
            registration_end=row["registration_end"],
            admission_ticket_available_on=row["ticket_date"],
            exam_date_raw=row["exam_date"], exam_start=row["exam_date"],
            exam_end=row["exam_date"], exam_start_time="10:00",
            result_date=row["result_date"],
        )
        events.append(event)
    return events


def import_events(connection: sqlite3.Connection, events: list[dict]) -> None:
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID, "title": "2027년 한국실용글쓰기검정 연간 일정 안내",
            "provider": "(사)한국국어능력평가협회", "source_url": SOURCE_URL,
            "raw_path": str(IMAGE.relative_to(ROOT)).replace("\\", "/"),
            "retrieved_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
            "source_modified_at": "2026-11-12", "sha256": IMAGE_SHA256,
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
        "source_url": SOURCE_URL, "image_url": IMAGE_URL,
        "current_schedule_url": SCHEDULE_URL,
        "html_sha256": HTML_SHA256, "image_sha256": IMAGE_SHA256,
        "qualification_id": QUALIFICATION_ID, "event_count": len(events),
        "events": rows, "imported": args.do_import,
        "basis": "Seven rows visually transcribed from the hash-pinned official annual poster; round 123 independently visible in the official HTML schedule page.",
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
