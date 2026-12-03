"""Import two December e-Test Professionals exams from the issuer's timetable.

The official homepage links a 2026 annual timetable JPEG. Each December row
was visually transcribed from that JPEG, with both source files hash-pinned.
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
HOME = ROOT / "raw" / "etest_2026_official_home_20261203.html"
IMAGE = ROOT / "raw" / "etest_2026_annual_official.jpg"
AUDIT = ROOT / "audit_etest_2026_december.json"
SOURCE_ID = "etest-2026-december"
SOURCE_URL = "http://www.e-test.co.kr/jsp/index.jsp"
IMAGE_URL = (
    "https://files.e-test.co.kr/commonfile/pics/etest/back/202511/"
    "MjAyNrPiILssKPAz8GksPiw7V8x1764313378754.jpg"
)
HOME_SHA256 = "0acfb58586bf81e19c4a3f479b0581ac0b5a16d3286118a87744ee053f314a78"
IMAGE_SHA256 = "c2c8971d2bc532cd8f742e77205a156df375954f07ea050afd66648b1e3419b5"
QUALIFICATION_ID = "P:2008-0650"
QUALIFICATION_NAME = "e-TestProfessional"
ISSUER = "(사)한국창의인성교육연구원"

# The 2026 annual schedule image's last two rows, visually checked 2026-12-03.
ROWS = (
    ("2026-10-01", "2026-11-28", "2026-12-05", "2026-12-19"),
    ("2026-10-01", "2026-12-12", "2026-12-19", "2027-01-02"),
)


def official_rows() -> list[dict]:
    raw_home = HOME.read_bytes()
    raw_image = IMAGE.read_bytes()
    if hashlib.sha256(raw_home).hexdigest() != HOME_SHA256:
        raise ValueError("Reviewed e-Test homepage changed")
    if hashlib.sha256(raw_image).hexdigest() != IMAGE_SHA256 or not raw_image.startswith(b"\xff\xd8\xff"):
        raise ValueError("Reviewed e-Test timetable image changed")
    page = BeautifulSoup(raw_home.decode("euc-kr"), "html.parser")
    links = [a for a in page.find_all("a", href="#")
             if a.get_text(" ", strip=True) == "연간 정기시험 일정"]
    if len(links) != 1 or IMAGE_URL not in links[0].get("onclick", ""):
        raise ValueError("e-Test homepage no longer links the reviewed timetable")
    rows = []
    for registration_start, registration_end, exam_date, result_date in ROWS:
        if not (date.fromisoformat(registration_start)
                < date.fromisoformat(registration_end)
                < date.fromisoformat(exam_date)
                < date.fromisoformat(result_date)):
            raise ValueError("e-Test timetable transcription has invalid date order")
        if date.fromisoformat(exam_date).weekday() != 5 or date.fromisoformat(result_date).weekday() != 5:
            raise ValueError("e-Test timetable exam/result should be Saturday")
        rows.append({
            "registration_start": registration_start,
            "registration_end": registration_end,
            "exam_date": exam_date,
            "result_date": result_date,
            "official_image_sha256": IMAGE_SHA256,
        })
    return rows


def catalog_identity(connection: sqlite3.Connection) -> None:
    row = connection.execute(
        "SELECT id,name,managing_body,status,registration_number,family "
        "FROM qualification WHERE id=?", (QUALIFICATION_ID,),
    ).fetchone()
    expected = (QUALIFICATION_ID, QUALIFICATION_NAME, ISSUER, "등록완료", "2008-0650", "private")
    if row != expected:
        raise ValueError(f"e-Test PQI identity changed: {row}")


def build_events(rows: list[dict]) -> list[dict]:
    events = []
    for index, row in enumerate(rows, 1):
        day = row["exam_date"]
        event = empty_event(f"{SOURCE_ID}:{day}", SOURCE_ID, index,
                            QUALIFICATION_NAME, row)
        event.update(
            source_record_id=f"2026:{day}",
            source_record_url=IMAGE_URL,
            qualification_id=QUALIFICATION_ID,
            qualification_type="등록민간자격",
            exam_title=f"2026년 e-Test Professionals {int(day[5:7])}월 {int(day[8:10])}일 정기시험",
            exam_kind="정기시험", round_label=f"{int(day[5:7])}월 {int(day[8:10])}일",
            phase="practical", phase_raw="실기",
            schedule_year="2026", schedule_year_basis="official_issuer_annual_timetable_image",
            registration_start=row["registration_start"],
            registration_end=row["registration_end"],
            online_registration_raw=f"{row['registration_start']}~{row['registration_end']}",
            online_registration_start=row["registration_start"],
            online_registration_end=row["registration_end"],
            exam_date_raw=day, exam_start=day, exam_end=day,
            result_date=row["result_date"],
        )
        events.append(event)
    return events


def import_events(connection: sqlite3.Connection, events: list[dict]) -> None:
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "2026년 e-Test Professionals 연간시험일정표",
            "provider": ISSUER,
            "source_url": SOURCE_URL,
            "raw_path": str(IMAGE.relative_to(ROOT)).replace("\\", "/"),
            "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
            "source_modified_at": None,
            "sha256": IMAGE_SHA256,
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
        catalog_identity(connection)
        events = build_events(rows)
        if args.do_import:
            import_events(connection, events)
    args.audit_output.write_text(json.dumps({
        "checked_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "official_home": SOURCE_URL,
        "official_image": IMAGE_URL,
        "home_sha256": HOME_SHA256,
        "image_sha256": IMAGE_SHA256,
        "qualification_id": QUALIFICATION_ID,
        "events": rows,
        "image_transcription_note": "Rows were visually checked against the issuer-linked JPEG.",
        "imported": args.do_import,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events)}))


if __name__ == "__main__":
    main()
