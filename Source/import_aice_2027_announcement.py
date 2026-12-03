"""Import AICE's announced 2027 exam dates from its official notice image.

The November 11 notice is a 1000×2271 JPEG timetable, linked by the official
notice JSON. Exact registration and examination dates were manually reviewed
against that image. It does not announce result dates; those remain null.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup
from PIL import Image

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
NOTICE_JSON = ROOT / "raw" / "aice_2027_notice_17952.json"
NOTICE_IMAGE = ROOT / "raw" / "aice_2027_notice_17952.jpg"
AUDIT = ROOT / "audit_aice_2027_announcement.json"
SOURCE_ID = "aice-2027-official-notice"
SOURCE_URL = "https://aice.study/board/notice/detail/17952"
IMAGE_URL = "https://restapi.ktaidu.kt.co.kr/hub-api/api/v1/files/images/01c1142c-c502-47e2-ac45-c21b8406d8af.jpg"
NOTICE_SHA256 = "caf7cb97bb7be081fbfa7b14107768fcde9d7146afc7dc67f211e40055fc44b0"
IMAGE_SHA256 = "699950b183adf60233946b61348f82712dfd015bcabf5f14a9c5f45fd201b805"
FUTURE_QID = "P:2023-003043"
GENERAL_QID = "P:2022-004642"

# grade, round, registration online start/end, exam dates, optional offline
# registration start/end and offline exam day. Transcribed from the official
# image, not extrapolated from monthly patterns.
ROUNDS = (
    ("future", 1, "2026-12-28", "2027-01-22", ("2027-01-30",), None),
    ("future", 2, "2027-03-22", "2027-04-16", ("2027-04-24",), None),
    ("future", 3, "2027-06-28", "2027-07-23", ("2027-07-31",), None),
    ("future", 4, "2027-09-27", "2027-10-22", ("2027-10-30",), None),
    ("junior", 1, "2026-12-28", "2027-01-22", ("2027-01-30",), None),
    ("junior", 2, "2027-03-22", "2027-04-16", ("2027-04-24",), None),
    ("junior", 3, "2027-06-28", "2027-07-23", ("2027-07-31",), None),
    ("junior", 4, "2027-09-27", "2027-10-22", ("2027-10-30",), None),
    ("basic", 1, "2027-02-01", "2027-02-19", ("2027-02-26", "2027-02-27"), None),
    ("basic", 2, "2027-05-03", "2027-05-21", ("2027-05-28", "2027-05-29"),
     ("2027-05-03", "2027-05-14", "2027-05-29")),
    ("basic", 3, "2027-08-02", "2027-08-20", ("2027-08-27", "2027-08-28"),
     ("2027-08-02", "2027-08-13", "2027-08-28")),
    ("basic", 4, "2027-11-01", "2027-11-19", ("2027-11-26", "2027-11-27"), None),
    ("associate", 1, "2027-03-01", "2027-03-19", ("2027-03-26", "2027-03-27"), None),
    ("associate", 2, "2027-05-31", "2027-06-18", ("2027-06-25", "2027-06-26"),
     ("2027-05-31", "2027-06-11", "2027-06-26")),
    ("associate", 3, "2027-08-30", "2027-09-17", ("2027-09-24", "2027-09-25"),
     ("2027-08-30", "2027-09-10", "2027-09-25")),
    ("associate", 4, "2027-11-22", "2027-12-10", ("2027-12-17", "2027-12-18"), None),
    ("professional", 1, "2027-03-01", "2027-03-19", ("2027-03-26", "2027-03-27"), None),
    ("professional", 2, "2027-08-30", "2027-09-17", ("2027-09-24", "2027-09-25"), None),
)


def _source_verified() -> None:
    notice_raw = NOTICE_JSON.read_bytes()
    image_raw = NOTICE_IMAGE.read_bytes()
    if (hashlib.sha256(notice_raw).hexdigest() != NOTICE_SHA256
            or hashlib.sha256(image_raw).hexdigest() != IMAGE_SHA256):
        raise ValueError("Reviewed AICE notice or image changed")
    notice = json.loads(notice_raw)["data"]["detail"]
    if (notice["id"] != 17952
            or notice["title"] != "[안내] 2027년 AICE 시험 일정 안내"
            or notice["created_at"] != "2026-11-11"):
        raise ValueError("AICE 2027 notice identity changed")
    images = [img.get("src") for img in
              BeautifulSoup(notice["content"], "html.parser").find_all("img")]
    if images != [IMAGE_URL]:
        raise ValueError(f"AICE notice image link changed: {images}")
    with Image.open(NOTICE_IMAGE) as image:
        if image.size != (1000, 2271) or image.format != "JPEG":
            raise ValueError("AICE 2027 timetable image dimensions changed")


def official_rows() -> list[dict]:
    _source_verified()
    rows = []
    for grade, round_number, registration_start, registration_end, days, offline in ROUNDS:
        qid = FUTURE_QID if grade == "future" else GENERAL_QID
        if (not date.fromisoformat(registration_start)
                <= date.fromisoformat(registration_end)
                < date.fromisoformat(days[0])):
            raise ValueError(f"Invalid AICE registration order: {grade} {round_number}")
        if len(days) > 1 and (
                date.fromisoformat(days[0]).weekday() != 4
                or date.fromisoformat(days[1]).weekday() != 5):
            raise ValueError(f"AICE two-day round is not Friday/Saturday: {days}")
        if len(days) == 1 and date.fromisoformat(days[0]).weekday() != 5:
            raise ValueError(f"AICE Future/Junior test is not Saturday: {days}")
        if offline and not (
                registration_start == offline[0]
                and date.fromisoformat(offline[1]) < date.fromisoformat(registration_end)
                and offline[2] == days[-1]):
            raise ValueError(f"Invalid AICE offline registration: {grade} {round_number}")
        for day in days:
            rows.append({
                "grade": grade, "qualification_id": qid,
                "round": round_number, "registration_start": registration_start,
                "registration_end": registration_end, "exam_date": day,
                "offline_registration_start": offline[0] if offline and day == offline[2] else None,
                "offline_registration_end": offline[1] if offline and day == offline[2] else None,
                "offline_exam_day": bool(offline and day == offline[2]),
            })
    if Counter(row["grade"] for row in rows) != {
            "future": 4, "junior": 4, "basic": 8,
            "associate": 8, "professional": 4}:
        raise ValueError("AICE announced grade counts changed")
    if len({(r["grade"], r["exam_date"]) for r in rows}) != 28:
        raise ValueError("Duplicate AICE grade and date")
    return rows


def catalog_identities(connection: sqlite3.Connection) -> None:
    expected = {
        FUTURE_QID: ("AICE Future", "1급,2급,3급", "2023-003043"),
        GENERAL_QID: ("AI CERTIFICATE FOR EVERYONE",
                      "Professional,Associate,Basic,Junior", "2022-004642"),
    }
    for qid, (name, grade, registration) in expected.items():
        row = connection.execute(
            "SELECT id,name,grade,managing_body,status,registration_number,family "
            "FROM qualification WHERE id=?", (qid,),
        ).fetchone()
        if row != (qid, name, grade, "주식회사 케이티", "등록완료", registration,
                   "private"):
            raise ValueError(f"AICE PQI identity changed for {qid}: {row}")
        acquired = connection.execute(
            "SELECT annual_reported_count FROM private_acquisition_evidence "
            "WHERE qualification_id=? AND period_year=2025", (qid,),
        ).fetchone()
        if acquired is None or acquired[0] <= 1000:
            raise ValueError(f"AICE cumulative >1,000 not proven for {qid}")


def build_events(rows: list[dict]) -> list[dict]:
    events = []
    for index, row in enumerate(rows, 1):
        grade = row["grade"]
        day = row["exam_date"]
        event = empty_event(f"{SOURCE_ID}:{grade}:{day}", SOURCE_ID, index,
                            "AICE Future" if grade == "future" else "AI CERTIFICATE FOR EVERYONE", row)
        event.update(
            source_record_id=f"{grade}:{row['round']}:{day}",
            source_record_url=SOURCE_URL,
            qualification_id=row["qualification_id"],
            qualification_type="등록민간자격",
            exam_title=f"2027년 AICE {grade.title()} {row['round']}회",
            exam_kind="정기시험", round_label=f"{row['round']}회",
            phase="unspecified",
            phase_raw="1급, 2급, 3급" if grade == "future" else "시험",
            schedule_year="2027", schedule_year_basis="official_issuer_notice_image",
            registration_start=row["registration_start"],
            registration_end=row["registration_end"],
            online_registration_raw=f"{row['registration_start']}~{row['registration_end']}",
            online_registration_start=row["registration_start"],
            online_registration_end=row["registration_end"],
            in_person_registration_raw=(
                f"{row['offline_registration_start']}~{row['offline_registration_end']}"
                if row["offline_exam_day"] else None),
            in_person_registration_start=row["offline_registration_start"],
            in_person_registration_end=row["offline_registration_end"],
            exam_date_raw=day, exam_start=day, exam_end=day,
            exam_location="온라인 및 오프라인" if row["offline_exam_day"] else None,
        )
        events.append(event)
    return events


def import_events(connection: sqlite3.Connection, events: list[dict]) -> None:
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID, "title": "2027년 AICE 시험 일정 안내",
            "provider": "KT AICE", "source_url": SOURCE_URL,
            "raw_path": str(NOTICE_IMAGE.relative_to(ROOT)).replace("\\", "/"),
            "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
            "source_modified_at": "2026-11-11", "sha256": IMAGE_SHA256,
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
        catalog_identities(connection)
        events = build_events(rows)
        if args.do_import:
            import_events(connection, events)
    args.audit_output.write_text(json.dumps({
        "notice_url": SOURCE_URL, "notice_json_sha256": NOTICE_SHA256,
        "image_url": IMAGE_URL, "image_sha256": IMAGE_SHA256,
        "transcription": "Manually reviewed the 1000x2271 official timetable image.",
        "result_date_limit": "The announcement does not publish result dates.",
        "excluded_aice_generative": "2025 published acquisitions total 42; no verified cumulative total above 1,000.",
        "events": rows, "imported": args.do_import,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events)}))


if __name__ == "__main__":
    main()
