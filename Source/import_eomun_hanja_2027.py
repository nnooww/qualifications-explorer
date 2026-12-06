"""Import the four 2027 regular Hanja exams announced by 한국어문회.

The issuer published the calendar as an image. Dates below were visually
transcribed from that exact archived image and are pinned to its SHA-256.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
IMAGE = ROOT / "raw" / "eomun_hanja_2027_popup_20261206.jpg"
HOMEPAGE = ROOT / "raw" / "eomun_hanja_home_2027_live_20261206.html"
AUDIT = ROOT / "audit_eomun_hanja_2027.json"
SOURCE_ID = "eomun-hanja-2027-regular"
IMAGE_URL = (
    "https://www.hanja.re.kr/data/public/files/COM_POPUP_NOTICE/20261126/"
    "104937569_00793e12-a475-4e49-a6d2-c4ef9bac04d2.jpg"
)
HOMEPAGE_URL = "https://www.hanja.re.kr/"
IMAGE_SHA256 = "dc0b1811795b6ce29336c692ec47051d8773b496cae7fe44fba0d2e15a15f2d1"
HOMEPAGE_SHA256 = "d2bd0d0056191b5cff866c29f698be5c44ea4a2fa638136138d8f39875f818bc"
QUALIFICATION_ID = "P:2008-0645"

# Reviewed directly from the issuer's image headed "2027년 전국한자능력검정시험 일정".
REVIEWED_ROWS = (
    (116, "2027-01-25", "2027-01-29", "2027-02-27", "2027-03-26"),
    (117, "2027-04-26", "2027-04-30", "2027-05-29", "2027-06-25"),
    (118, "2027-07-20", "2027-07-23", "2027-08-21", "2027-09-24"),
    (119, "2027-10-18", "2027-10-22", "2027-11-13", "2027-12-10"),
)


def reviewed_rows() -> list[dict]:
    image = IMAGE.read_bytes()
    homepage = HOMEPAGE.read_bytes()
    if hashlib.sha256(image).hexdigest() != IMAGE_SHA256:
        raise ValueError("Official 2027 Hanja image changed; review the dates again")
    if hashlib.sha256(homepage).hexdigest() != HOMEPAGE_SHA256:
        raise ValueError("Archived Hanja homepage changed; review the source link again")
    if IMAGE_URL.rsplit("/", 1)[-1].encode() not in homepage:
        raise ValueError("Issuer homepage no longer references the archived calendar")
    if "2027년 전국한자능력검정시험 일정".encode() not in homepage:
        raise ValueError("Archived homepage does not identify the 2027 calendar")
    rows = []
    for round_number, registration_start, registration_end, exam_date, result_date in REVIEWED_ROWS:
        days = tuple(map(date.fromisoformat, (
            registration_start, registration_end, exam_date, result_date,
        )))
        if not (days[0] <= days[1] < days[2] < days[3]):
            raise ValueError(f"Invalid date order for round {round_number}")
        if tuple(day.weekday() for day in days) != (
            (1 if round_number == 118 else 0), 4, 5, 4,
        ):
            raise ValueError(f"Weekdays differ from issuer image for round {round_number}")
        rows.append({
            "round": round_number,
            "registration_start": registration_start,
            "registration_end": registration_end,
            "exam_date": exam_date,
            "result_date": result_date,
            "source_image_sha256": IMAGE_SHA256,
        })
    if [row["round"] for row in rows] != [116, 117, 118, 119]:
        raise ValueError("2027 regular Hanja rounds changed")
    return rows


def catalog_identity(connection: sqlite3.Connection) -> dict:
    connection.row_factory = sqlite3.Row
    row = connection.execute(
        "SELECT id,name,family,managing_body,status,registration_number "
        "FROM qualification WHERE id=?", (QUALIFICATION_ID,),
    ).fetchone()
    identity = dict(row) if row else None
    expected = {
        "id": QUALIFICATION_ID,
        "name": "한자능력급수",
        "family": "private",
        "managing_body": "(사)한국어문회",
        "status": "등록완료",
        "registration_number": "2008-0645",
    }
    if identity != expected:
        raise ValueError(f"Korean Language Society PQI identity changed: {identity}")
    return identity


def build_events(rows: list[dict], identity: dict) -> list[dict]:
    events = []
    for source_row, row in enumerate(rows, start=1):
        number = row["round"]
        event = empty_event(
            f"{SOURCE_ID}:{number}", SOURCE_ID, source_row, identity["name"], row,
        )
        event.update(
            source_record_id=f"2027:regular:{number}",
            source_record_url=IMAGE_URL,
            qualification_id=QUALIFICATION_ID,
            qualification_type="등록민간자격",
            exam_title=f"2027년 제{number}회 전국한자능력검정시험",
            exam_kind="정기시험",
            round_label=f"제{number}회 정기시험",
            phase="unspecified",
            phase_raw="정기검정",
            schedule_year="2027",
            schedule_year_basis="official_issuer_schedule",
            registration_start=row["registration_start"],
            registration_end=row["registration_end"],
            online_registration_raw=(
                f"{row['registration_start']}~{row['registration_end']}"
            ),
            online_registration_start=row["registration_start"],
            online_registration_end=row["registration_end"],
            exam_date_raw=row["exam_date"],
            exam_start=row["exam_date"],
            exam_end=row["exam_date"],
            result_date=row["result_date"],
        )
        events.append(event)
    return events


def import_events(connection: sqlite3.Connection, events: list[dict]) -> None:
    source = {
        "id": SOURCE_ID,
        "title": "2027년 한국어문회 전국한자능력검정시험 정기 일정",
        "provider": "(사)한국어문회",
        "source_url": IMAGE_URL,
        "raw_path": str(IMAGE.relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "source_modified_at": None,
        "sha256": IMAGE_SHA256,
        "rows": len(events),
    }
    connection.execute("PRAGMA foreign_keys = ON")
    days = tuple(event["exam_start"] for event in events)
    placeholders = ",".join("?" for _ in days)
    conflicting = connection.execute(
        "SELECT id,source_id,exam_start FROM exam_event "
        f"WHERE qualification_id=? AND exam_start IN ({placeholders}) AND source_id<>?",
        (QUALIFICATION_ID, *days, SOURCE_ID),
    ).fetchall()
    if conflicting:
        raise ValueError(f"Another source already covers these Hanja exam dates: {conflicting}")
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
    rows = reviewed_rows()
    with sqlite3.connect(args.database, timeout=30) as connection:
        identity = catalog_identity(connection)
        events = build_events(rows, identity)
        if args.do_import:
            import_events(connection, events)
    args.audit_output.write_text(json.dumps({
        "source_url": IMAGE_URL,
        "homepage_url": HOMEPAGE_URL,
        "source_image_sha256": IMAGE_SHA256,
        "homepage_sha256": HOMEPAGE_SHA256,
        "transcription": "Visually transcribed from the issuer's 2027 calendar image; weekdays and date order checked",
        "qualification_identity": identity,
        "scope_note": "All four regular rounds. The issuer warns that registration may close early and dates may change by venue.",
        "events": rows,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events)}))


if __name__ == "__main__":
    main()
