"""Import the grade-specific dates in KDIMA's official 2027 annual timetable.

The notice publishes examination days and regions, but gives only approximate
application and result timing. Leave those exact date fields empty. Both the
official HTML and the embedded timetable image are pinned before transcription.

    python import_kdima_dental_2027.py           # verify and audit
    python import_kdima_dental_2027.py --import  # replace this source's events
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source
from import_kdima_dental_2026_winter import catalog_identity


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
HTML = ROOT / "raw" / "kdima_dental_2027_notice.html"
IMAGE = ROOT / "raw" / "kdima_dental_2027_schedule.jpg"
AUDIT = ROOT / "audit_kdima_dental_2027.json"
SOURCE_ID = "kdima-dental-2027-annual"
SOURCE_URL = "https://kdima.or.kr/notice/1632"
IMAGE_URL = (
    "https://kdima.or.kr/data/editor/2611/"
    "20261126141551_4df81aba99799ffbc5ced4be69dc93a2_60cp.jpg"
)
HTML_SHA256 = "790d183a6925e4cca53ffe57da2f310a2c3d947aa8680f1d73a0d736968ac9db"
IMAGE_SHA256 = "576e28dc9b33307f7c9a1a2b10378b4ed59d6eee9067f791c248d23a1db14fcd"
QUALIFICATION_ID = "P:2015-006363"

# Each row was checked visually against the pinned official JPEG. The three
# written grades use the same six examination days, with distinct round labels.
WRITTEN = (
    ("2027-02-21", 90, 86, "서울, 부산, 대전"),
    ("2027-04-18", 91, 87, "서울, 부산, 대전, 제주"),
    ("2027-06-20", 92, 88, "서울, 부산, 광주, 대전, 대구"),
    ("2027-08-15", 93, 89, "서울, 부산, 대전"),
    ("2027-10-17", 94, 90, "서울, 부산, 대전, 제주"),
    ("2027-12-19", 95, 91, "서울, 부산, 광주, 대전, 대구"),
)
PRACTICAL = (
    "2027-03-21", "2027-05-16", "2027-07-18",
    "2027-09-19", "2027-11-21", "2028-01-16",
)
FIRST_GRADE = (("2027-06-20", 30), ("2027-12-19", 31))


def verify_official_notice() -> None:
    raw_html = HTML.read_bytes()
    raw_image = IMAGE.read_bytes()
    if hashlib.sha256(raw_html).hexdigest() != HTML_SHA256:
        raise ValueError("Reviewed KDIMA 2027 notice HTML changed")
    if hashlib.sha256(raw_image).hexdigest() != IMAGE_SHA256 or not raw_image.startswith(b"\xff\xd8\xff"):
        raise ValueError("Reviewed KDIMA 2027 timetable image changed")
    page = BeautifulSoup(raw_html, "html.parser")
    if "2027년 치과보험청구사 연간 시험 일정안내" not in page.get_text(" ", strip=True):
        raise ValueError("KDIMA 2027 notice title changed")
    if "2026-11-26 14:16" not in page.get_text(" ", strip=True):
        raise ValueError("KDIMA 2027 notice publication time changed")
    embedded = page.select_one("#bo_v_con img[src]")
    if embedded is None or embedded.get("src") != IMAGE_URL:
        raise ValueError("KDIMA notice does not embed the reviewed timetable")
    notice = page.select_one("#bo_v_con").get_text(" ", strip=True)
    for statement in ("평균 40일 이전", "3주전", "10일이내"):
        if statement not in notice:
            raise ValueError("KDIMA approximate application or result guidance changed")


def official_rows() -> list[dict]:
    verify_official_notice()
    rows: list[dict] = []
    for day, third_round, second_round, region in WRITTEN:
        rows.append({"grade": "3급", "phase": "written", "phase_raw": "3급 필기",
                     "round": f"제{third_round}회", "exam_date": day, "region": region})
        rows.append({"grade": "2급", "phase": "written", "phase_raw": "2급 필기",
                     "round": f"제{second_round}회", "exam_date": day, "region": region})
    for day in PRACTICAL:
        rows.append({"grade": "2급", "phase": "practical", "phase_raw": "2급 실기",
                     "round": None, "exam_date": day, "region": "서울, 부산, 대전"})
    for day, round_no in FIRST_GRADE:
        region = next(region for written_day, _, _, region in WRITTEN if written_day == day)
        rows.append({"grade": "1급", "phase": "written", "phase_raw": "1급 서술",
                     "round": f"제{round_no}회", "exam_date": day, "region": region})
    if len(rows) != 20:
        raise ValueError("KDIMA annual timetable should have 20 grade-specific events")
    if len({(row["grade"], row["phase"], row["exam_date"]) for row in rows}) != 20:
        raise ValueError("Duplicate KDIMA grade, phase and day")
    if any(date.fromisoformat(row["exam_date"]).weekday() != 6 for row in rows):
        raise ValueError("KDIMA 2027 examination day is not Sunday; review the image")
    return rows


def build_events(rows: list[dict], identity: dict) -> list[dict]:
    events = []
    for number, row in enumerate(rows, 1):
        slug = f"{row['exam_date']}:{row['grade']}:{row['phase']}"
        event = empty_event(f"{SOURCE_ID}:{slug}", SOURCE_ID, number, identity["name"],
                            {**row, "official_image_sha256": IMAGE_SHA256,
                             "application_and_result_dates": "not published as exact days"})
        event.update(
            source_record_id=f"image:{slug}", source_record_url=SOURCE_URL,
            qualification_id=identity["id"], qualification_type="등록민간자격",
            exam_title=f"치과보험청구사 {row['phase_raw']} {row['round'] or ''}".strip(),
            exam_kind="2027 연간시험", round_label=f"{row['grade']} {row['round'] or ''}".strip(),
            phase=row["phase"], phase_raw=row["phase_raw"],
            schedule_year=row["exam_date"][:4],
            schedule_year_basis="official_issuer_schedule_image",
            exam_date_raw=row["exam_date"],
            exam_start=row["exam_date"], exam_end=row["exam_date"],
            exam_location=row["region"],
        )
        events.append(event)
    return events


def import_events(connection: sqlite3.Connection, events: list[dict]) -> None:
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID, "title": "2027년 치과보험청구사 연간 시험 일정안내",
            "provider": "대한치과건강보험협회", "source_url": SOURCE_URL,
            "raw_path": str(IMAGE.relative_to(ROOT)).replace("\\", "/"),
            "retrieved_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
            "source_modified_at": "2026-11-26", "sha256": IMAGE_SHA256,
            "rows": len(events),
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, events)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DB)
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
        "checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "official_notice": SOURCE_URL, "image_url": IMAGE_URL,
        "html_sha256": HTML_SHA256, "image_sha256": IMAGE_SHA256,
        "qualification_id": QUALIFICATION_ID, "event_count": len(events),
        "events": rows,
        "date_limit": "Only examination days and regions are exact; application and result timing is approximate in the official notice.",
        "imported": args.do_import,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
