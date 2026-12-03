"""Import the issuer's 2027 Q1 학습인지교육상담전문가 2급 exam.

The course page separately states enrolment, teaching, exam registration,
exam, and result dates. Only the last three become exam-event dates.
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
RAW = ROOT / "raw" / "kocla_2027_q1_exam_20261203.html"
AUDIT = ROOT / "audit_kocla_2027_q1.json"
SOURCE_ID = "kocla-2027-q1-learning-counselor"
SOURCE_URL = "https://www.koclaedu.com/course/course_view.jsp?cid=121140&gn=course&id=210966&ln=allcourses"
RAW_SHA256 = "d1a383d2923dcfe8ed35bff4b29d6be091d75363b6f7c639e11ebb0f3ccb69bb"
QUALIFICATION_ID = "P:2020-006067"
KST = timezone(timedelta(hours=9))


def reviewed_dates() -> dict:
    raw = RAW.read_bytes()
    if hashlib.sha256(raw).hexdigest() != RAW_SHA256:
        raise ValueError("Official learning-counselor page changed; review before import")
    text = BeautifulSoup(raw, "html.parser").get_text(" ", strip=True)
    markers = (
        "한국인지학습협회 자격과정 학습인지교육상담전문가 2급",
        "자격번호 : 2020-006067",
        "2027년 1분기 교육 일정",
        "자격검정시험 원서접수 2027.03.14 ~ 2027.03.21(일)",
        "자격검정시험 2027.03.28(일)",
        "합격자 발표 2027.04.04(일)",
    )
    if not all(marker in text for marker in markers):
        raise ValueError("Qualification identity or 2027 Q1 exam fields changed")
    if any(date.fromisoformat(day).weekday() != 6 for day in
           ("2027-03-14", "2027-03-21", "2027-03-28", "2027-04-04")):
        raise ValueError("Official Sunday labels disagree with calendar")
    return {
        "grade": "2급", "quarter": "2027년 1분기",
        "registration_start": "2027-03-14", "registration_end": "2027-03-21",
        "exam_date": "2027-03-28", "result_date": "2027-04-04",
    }


def catalog_identity(connection: sqlite3.Connection) -> dict:
    connection.row_factory = sqlite3.Row
    row = connection.execute(
        "SELECT id,name,family,status,managing_body,registration_number,grade "
        "FROM qualification WHERE id=?", (QUALIFICATION_ID,),
    ).fetchone()
    if row is None:
        raise ValueError("PQI learning-counselor registration missing")
    identity = dict(row)
    if (identity["name"] != "학습인지교육상담전문가"
            or identity["managing_body"] != "한국인지학습협회"
            or identity["family"] != "private" or identity["status"] != "등록완료"
            or identity["registration_number"] != "2020-006067"
            or "2급" not in (identity["grade"] or "")):
        raise ValueError(f"PQI learning-counselor identity changed: {identity}")
    return identity


def build_event(official: dict, identity: dict) -> dict:
    event = empty_event(SOURCE_ID, SOURCE_ID, 1, identity["name"], official)
    event.update(
        source_record_id="2027-Q1-2", source_record_url=SOURCE_URL,
        qualification_id=QUALIFICATION_ID, qualification_type="등록민간자격",
        exam_title="2027년 1분기 학습인지교육상담전문가 2급 자격검정",
        exam_kind="과정별 자격검정", round_label="2027년 1분기 2급",
        phase="unspecified", phase_raw="자격검정",
        schedule_year="2027", schedule_year_basis="official_issuer_course_exam_notice",
        registration_start=official["registration_start"],
        registration_end=official["registration_end"],
        exam_date_raw=official["exam_date"], exam_start=official["exam_date"],
        exam_end=official["exam_date"], result_date=official["result_date"],
    )
    return event


def import_event(connection: sqlite3.Connection, event: dict) -> None:
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID, "title": "2027년 1분기 학습인지교육상담전문가 2급 자격과정",
            "provider": "한국인지학습협회", "source_url": SOURCE_URL,
            "raw_path": str(RAW.relative_to(ROOT)).replace("\\", "/"),
            "retrieved_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
            "source_modified_at": None, "sha256": RAW_SHA256, "rows": 1,
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.execute(INSERT_EVENT, event)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    official = reviewed_dates()
    with sqlite3.connect(args.database, timeout=30) as connection:
        identity = catalog_identity(connection)
        event = build_event(official, identity)
        if args.do_import:
            import_event(connection, event)
    args.audit_output.write_text(json.dumps({
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "source_url": SOURCE_URL, "raw_sha256": RAW_SHA256,
        "qualification_id": QUALIFICATION_ID, "dates": official,
        "scope": "2027 Q1 grade 2 exam only; course enrolment and class dates excluded",
        "imported": args.do_import,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": 1}, ensure_ascii=False))


if __name__ == "__main__":
    main()
