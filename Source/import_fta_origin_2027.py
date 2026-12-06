"""Import the two 2027 origin-certification exams from their issuer's plan.

The issuer placed the timetable in a PNG. The pinned image capture was read
visually against the issuer's notice. Its SHA-256 prevents a later capture
from silently changing the dates in the database.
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
IMAGE_CAPTURE = ROOT / "raw" / "fta_origin_2027_schedule_capture.png"
NOTICE_TEXT = ROOT / "raw" / "fta_origin_2027_notice_reader.txt"
AUDIT = ROOT / "audit_fta_origin_2027.json"
IMAGE_CAPTURE_SHA256 = "df4f20469cd500e6e895b539a7d82ec2fa1510e33c1fbeb16fd5ce4029bcf7c5"
NOTICE_TEXT_SHA256 = "32d49fbaff817f1011c27c176cc81b4acb5bcc80f3bbfbb972f8f74aa4eeb01f"
SOURCE_ID = "fta-origin-exams-2027"
NOTICE_URL = (
    "https://www.ftaedu.or.kr/bskin2/?boardDataIDX=5002&boardIDX=2"
    "&boardType=A&noticeYN=Y&page=201&type=view"
)
IMAGE_URL = (
    "https://www.ftaedu.or.kr/data/summernote/"
    "723777d0559de1a4667dadb9ffce9629.png"
)
CAPTURE_URL = "https://image.thum.io/get/width/1200/" + IMAGE_URL
PROVIDER = "한국원산지정보원"
QUALIFICATIONS = (
    ("P:2010-0438", "원산지관리사", "2010-0438", 40, "국가공인33회"),
    ("P:2015-004250", "원산지실무사", "2015-004250", 22, ""),
)
HELD_REGISTRATIONS = {"P:2010-0438", "P:2015-004250"}  # Both lack distinct-holder proof.
REVIEWED_DATES = {
    "exam_notice": "2027-06-30",
    "registration_start": "2027-07-02",
    "registration_end": "2027-07-15",
    "exam_date": "2027-08-07",
    "result_date": "2027-09-03",
}
WEEKDAYS = {
    "exam_notice": "수", "registration_start": "금",
    "registration_end": "목", "exam_date": "토", "result_date": "금",
}


def check_sources() -> None:
    for path, expected in ((IMAGE_CAPTURE, IMAGE_CAPTURE_SHA256),
                           (NOTICE_TEXT, NOTICE_TEXT_SHA256)):
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f"Pinned FTA source changed: {path}")
    notice = NOTICE_TEXT.read_text(encoding="utf-8")
    for marker in (
        "2027년도 국가공인 민간자격 원산지관리사 및 민간자격 원산지실무사 자격시험 시행계획",
        "등록일 2026-11-19", IMAGE_URL,
        "원산지관리사(국가공인번호:관세청 제2025-1호) : 1회 시행",
        "원산지실무사(민간자격 등록번호:제2015-004250호) : 1회 시행",
    ):
        if marker not in notice:
            raise ValueError(f"Official FTA notice identity changed: {marker}")
    for label, iso in REVIEWED_DATES.items():
        if "월화수목금토일"[date.fromisoformat(iso).weekday()] != WEEKDAYS[label]:
            raise ValueError(f"Reviewed FTA table weekday mismatch: {label}={iso}")
    if not (REVIEWED_DATES["exam_notice"] < REVIEWED_DATES["registration_start"]
            <= REVIEWED_DATES["registration_end"] < REVIEWED_DATES["exam_date"]
            < REVIEWED_DATES["result_date"]):
        raise ValueError("Reviewed FTA table dates are out of sequence")


def build_events(connection: sqlite3.Connection) -> list[dict]:
    events = []
    for index, (identifier, name, registration, round_number, accreditation) in enumerate(
        QUALIFICATIONS, start=1
    ):
        if identifier in HELD_REGISTRATIONS:
            continue
        row = connection.execute(
            "SELECT name,managing_body,status,registration_number,family "
            "FROM qualification WHERE id=?", (identifier,),
        ).fetchone()
        if row != (name, PROVIDER, "등록완료", registration, "private"):
            raise ValueError(f"Official FTA qualification identity changed: {identifier}={row}")
        raw = {
            "issuer_table_row": index,
            "issuer_round": round_number,
            "issuer_accreditation_round": accreditation or None,
            "notice_date": REVIEWED_DATES["exam_notice"],
            "registration_start": REVIEWED_DATES["registration_start"],
            "registration_end": REVIEWED_DATES["registration_end"],
            "exam_date": REVIEWED_DATES["exam_date"],
            "result_date": REVIEWED_DATES["result_date"],
            "date_transcription": "manually reviewed against pinned issuer timetable image",
            "official_image_url": IMAGE_URL,
        }
        event = empty_event(
            f"{SOURCE_ID}:{registration}", SOURCE_ID, index, name, raw,
        )
        event.update(
            source_record_id=f"2027:{registration}:round-{round_number}",
            source_record_url=NOTICE_URL,
            qualification_id=identifier,
            qualification_type="등록민간자격",
            exam_title=f"2027년 제{round_number}회 {name} 자격시험",
            exam_kind="원산지 자격시험",
            round_label=f"제{round_number}회",
            phase="unspecified", phase_raw="시험",
            schedule_year="2027",
            schedule_year_basis="official_issuer_annual_plan_image",
            registration_start=REVIEWED_DATES["registration_start"],
            registration_end=REVIEWED_DATES["registration_end"],
            online_registration_raw="7.2.(금) ~ 7.15.(목)",
            online_registration_start=REVIEWED_DATES["registration_start"],
            online_registration_end=REVIEWED_DATES["registration_end"],
            exam_date_raw="8.7.(토)",
            exam_start=REVIEWED_DATES["exam_date"],
            exam_end=REVIEWED_DATES["exam_date"],
            result_date=REVIEWED_DATES["result_date"],
        )
        events.append(event)
    return events


def import_events(connection: sqlite3.Connection, events: list[dict]) -> None:
    if any(event["qualification_id"] in HELD_REGISTRATIONS for event in events):
        raise ValueError("Origin exam import held until distinct-acquirer threshold is verified")
    if not events:
        raise ValueError("No origin exam is eligible for import")
    connection.execute("PRAGMA foreign_keys=ON")
    for event in events:
        duplicate = connection.execute(
            "SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=? "
            "AND source_id<>? LIMIT 1",
            (event["qualification_id"], event["exam_start"], SOURCE_ID),
        ).fetchone()
        if duplicate:
            raise ValueError(f"FTA exam already exists from another source: {duplicate}")
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "2027년도 원산지관리사 및 원산지실무사 자격시험 시행계획",
            "provider": PROVIDER,
            "source_url": NOTICE_URL,
            "raw_path": str(IMAGE_CAPTURE.relative_to(ROOT)).replace("\\", "/"),
            "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
            "source_modified_at": "2026-11-19",
            "sha256": IMAGE_CAPTURE_SHA256,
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
    check_sources()
    with sqlite3.connect(args.database, timeout=60) as connection:
        events = build_events(connection)
        if args.do_import:
            import_events(connection, events)
    args.audit_output.write_text(json.dumps({
        "official_notice_url": NOTICE_URL,
        "official_image_url": IMAGE_URL,
        "notice_published_on": "2026-11-19",
        "notice_text_snapshot": str(NOTICE_TEXT.relative_to(ROOT)).replace("\\", "/"),
        "notice_text_sha256": NOTICE_TEXT_SHA256,
        "image_capture_url": CAPTURE_URL,
        "image_capture_path": str(IMAGE_CAPTURE.relative_to(ROOT)).replace("\\", "/"),
        "image_capture_sha256": IMAGE_CAPTURE_SHA256,
        "image_capture_note": "The issuer PNG was captured through a remote screenshot service because direct access timed out; SHA-256 identifies the capture, not the original server bytes.",
        "visual_review": {
            "method": "Read both rows of the pinned issuer image at 1200 px width; checked all five printed weekdays against 2027 calendar dates.",
            "table_headers": ["구분", "회차", "시험일", "시험공고", "원서 접수기간", "합격자발표"],
            "rows": [
                {"qualification_id": "P:2010-0438", "printed_name": "원산지관리사", "printed_round": "제40회 (국가공인33회)", **REVIEWED_DATES},
                {"qualification_id": "P:2015-004250", "printed_name": "원산지실무사", "printed_round": "제22회", **REVIEWED_DATES},
            ],
            "same_date_evidence": "Both qualification rows in the same official image independently print 8.7.(토), with the same registration and result dates.",
        },
        "acquisition_review_note": "Annual pass or acquisition counts do not establish distinct cumulative holders by simple summation. Both 원산지관리사 and 원산지실무사 exam dates are held.",
        "held_qualifications": sorted(HELD_REGISTRATIONS),
        "imported": args.do_import,
        "event_count": len(events),
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events),
                      "exam_date": REVIEWED_DATES["exam_date"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
