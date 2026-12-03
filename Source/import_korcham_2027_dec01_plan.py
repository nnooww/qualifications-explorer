"""Stage and import KCCI's 2027 exam plan published on 2026-12-01.

The official image was visually transcribed and pinned by SHA-256. The eight
Business Information Visualization dates previously sourced from KCCI's
November start notice are replaced with the more complete December plan.
The catalog's old Customized Cosmetics exam operator is corrected to KCCI,
following the Ministry of Food and Drug Safety's 2024 change notice.

Run without --import to write an audit only; --import applies one transaction.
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
DB = ROOT / "catalog.sqlite3"
IMAGE = ROOT / "raw" / "kcci_2027_examschedule01.jpg"
AUDIT = ROOT / "audit_korcham_2027_dec01_plan.json"
SOURCE_ID = "korcham-2027-dec01-plan"
NOTICE_URL = "https://license.korcham.net/customer/noticeview.do?num=268906&pg=1&search=&word="
IMAGE_URL = "https://license.korcham.net/kor/images/common/img_2027_examschedule01.jpg"
OPERATOR_CHANGE_URL = "https://www.mfds.go.kr/brd/m_74/view.do?seq=44796"
IMAGE_SHA256 = "8447ef9e88f909af0b98e7faa1e978a6156da40353ab0fe7ec5b1126802e2469"
OLD_VISUAL_SOURCE_ID = "korcham-2027-always-notice"
VISUAL_ID = "LAW2026:20"
DISTRIBUTION_ID = "NP:유통관리사"
COSMETICS_ID = "NP:맞춤형화장품조제관리사"

# Exact source-image rows: qualification, round, phase, grade, registration,
# examination, result. None means KCCI publishes a rule rather than an opening
# date for these regional exam-center bookings.
FIXED_ROWS = (
    (DISTRIBUTION_ID, "유통관리사", 1, "written", "2·3급", "2027-04-01", "2027-04-07", "2027-04-24", "2027-05-25"),
    (DISTRIBUTION_ID, "유통관리사", 2, "written", "1·2·3급", "2027-07-22", "2027-07-28", "2027-08-14", "2027-09-13"),
    (DISTRIBUTION_ID, "유통관리사", 3, "written", "2·3급", "2027-11-04", "2027-11-10", "2027-11-27", "2027-12-28"),
    (COSMETICS_ID, "맞춤형화장품조제관리사", 1, "written", "단일등급", "2027-04-29", "2027-05-05", "2027-05-22", "2027-06-21"),
    (COSMETICS_ID, "맞춤형화장품조제관리사", 2, "written", "단일등급", "2027-09-02", "2027-09-08", "2027-09-25", "2027-10-25"),
)
VISUAL_DATES = {
    "written": ("2027-01-23", "2027-04-03", "2027-07-03", "2027-10-02"),
    "practical": ("2027-02-20", "2027-05-08", "2027-08-07", "2027-11-06"),
}


def source_digest() -> str:
    raw = IMAGE.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != IMAGE_SHA256 or not raw.startswith(b"\xff\xd8"):
        raise ValueError("KCCI's reviewed 2027 schedule image changed")
    return digest


def source_metadata() -> dict:
    return {
        "id": SOURCE_ID,
        "title": "2027년 대한상공회의소 자격검정 시행일정",
        "provider": "대한상공회의소 자격평가사업단",
        "source_url": NOTICE_URL,
        "raw_path": "raw/kcci_2027_examschedule01.jpg",
        "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "source_modified_at": "2026-12-01",
        "sha256": source_digest(),
        "rows": len(FIXED_ROWS) + sum(len(days) for days in VISUAL_DATES.values()),
    }


def official_events() -> list[dict]:
    source_digest()
    events: list[dict] = []
    for qid, name, round_number, phase, grade, reg_start, reg_end, exam_day, result_day in FIXED_ROWS:
        if not (reg_start <= reg_end < exam_day < result_day):
            raise ValueError(f"Invalid KCCI fixed-row dates: {name}, {round_number}")
        if date.fromisoformat(exam_day).weekday() != 5:
            raise ValueError(f"KCCI fixed-row exam is not Saturday: {name}, {round_number}")
        raw = {
            "source_image": IMAGE_URL,
            "source_section": "국가전문자격 정기시험",
            "qualification_name": name,
            "round": round_number,
            "phase": "필기",
            "grades": grade,
            "registration": [reg_start, reg_end],
            "exam_date": exam_day,
            "result_date": result_day,
        }
        event = empty_event(f"{SOURCE_ID}:{qid}:{round_number}", SOURCE_ID,
                            len(events) + 1, name, raw)
        event.update(
            source_record_id=f"2027:{name}:{round_number}",
            source_record_url=IMAGE_URL,
            qualification_id=qid,
            qualification_type="국가전문자격",
            exam_title=f"2027년 {name} 제{round_number}회 {grade} 필기",
            exam_kind="정기시험",
            round_label=f"제{round_number}회",
            phase=phase, phase_raw="필기",
            schedule_year="2027", schedule_year_basis="official_issuer_announcement",
            registration_start=reg_start, registration_end=reg_end,
            online_registration_raw=f"{reg_start}~{reg_end}",
            online_registration_start=reg_start, online_registration_end=reg_end,
            exam_date_raw=exam_day, exam_start=exam_day, exam_end=exam_day,
            result_date=result_day,
        )
        events.append(event)

    for phase, days in VISUAL_DATES.items():
        for round_number, exam_day in enumerate(days, 1):
            exam = date.fromisoformat(exam_day)
            if exam.weekday() != 5:
                raise ValueError(f"KCCI visualization exam is not Saturday: {exam_day}")
            # Latest official plan: written result next day; practical result
            # 41 days after exam, Friday at 10:00. Opening date is regional.
            result = exam + timedelta(days=1 if phase == "written" else 41)
            if phase == "practical" and result.weekday() != 4:
                raise ValueError(f"Practical result not Friday: {result}")
            deadline = exam - timedelta(days=4)
            phase_ko = "필기" if phase == "written" else "실기"
            raw = {
                "source_image": IMAGE_URL,
                "source_section": "상시시험",
                "qualification_name": "경영정보시각화능력",
                "round": round_number,
                "phase": phase_ko,
                "grade": "단일등급",
                "registration_rule": "개설일로부터 시험일 4일 전까지",
                "exam_date": exam_day,
                "result_rule": "필기 다음날 오전 10시" if phase == "written" else "실기 시험일로부터 41일 후 금요일 오전 10시",
                "result_date_derived": result.isoformat(),
                "center_availability_rule": "시험 개설 여부는 시험장별 상황에 따라 다름",
            }
            event = empty_event(f"{SOURCE_ID}:{VISUAL_ID}:{phase}:{round_number}", SOURCE_ID,
                                len(events) + 1, "경영정보시각화능력", raw)
            event.update(
                source_record_id=f"2027:경영정보시각화능력:{phase}:{round_number}",
                source_record_url=IMAGE_URL,
                qualification_id=VISUAL_ID,
                qualification_type="국가기술자격",
                exam_title=f"2027년 경영정보시각화능력 {phase_ko} 제{round_number}회",
                exam_kind="지정일 상시시험",
                round_label=f"제{round_number}회",
                phase=phase, phase_raw=phase_ko,
                schedule_year="2027", schedule_year_basis="official_issuer_announcement",
                registration_end=deadline.isoformat(),
                online_registration_raw="개설일로부터 시험일 4일 전까지",
                online_registration_end=deadline.isoformat(),
                exam_date_raw=exam_day, exam_start=exam_day, exam_end=exam_day,
                result_date=result.isoformat(),
            )
            events.append(event)
    if len(events) != 13:
        raise ValueError("Expected five national professional and eight visualization events")
    return events


def verify_catalog(connection: sqlite3.Connection) -> dict:
    connection.row_factory = sqlite3.Row
    expected = (
        (DISTRIBUTION_ID, "유통관리사", "national_professional"),
        (COSMETICS_ID, "맞춤형화장품조제관리사", "national_professional"),
        (VISUAL_ID, "경영정보시각화능력", "national_technical"),
    )
    identities = {}
    for qid, name, family in expected:
        row = connection.execute("SELECT id,name,family,managing_body,website FROM qualification WHERE id=?", (qid,)).fetchone()
        if not row or row["name"] != name or row["family"] != family:
            raise ValueError(f"Catalog identity differs from official KCCI title: {qid}")
        identities[qid] = dict(row)
    if identities[DISTRIBUTION_ID]["managing_body"] != "대한상공회의소":
        raise ValueError("Unexpected distribution-manager identity")
    if identities[COSMETICS_ID]["managing_body"] not in ("한국생산성본부", "대한상공회의소"):
        raise ValueError("Unexpected cosmetics-manager identity")
    return identities


def verify_existing(connection: sqlite3.Connection) -> list[dict]:
    rows = connection.execute(
        "SELECT id,source_id,qualification_id,phase,exam_start,result_date "
        "FROM exam_event WHERE source_id=? AND qualification_id=? ORDER BY exam_start",
        (OLD_VISUAL_SOURCE_ID, VISUAL_ID),
    ).fetchall()
    if len(rows) not in (0, 8):
        raise ValueError(f"Unexpected prior visualization count: {len(rows)}")
    if rows:
        actual = {(r["phase"], r["exam_start"]) for r in rows}
        expected = {(phase, day) for phase, days in VISUAL_DATES.items() for day in days}
        actual = {("practical" if p == "practical_or_oral" else p, day) for p, day in actual}
        if actual != expected or any(row["result_date"] for row in rows):
            raise ValueError("Existing 2027 visualization rows conflict with KCCI's new plan")
    return [dict(row) for row in rows]


def import_events(connection: sqlite3.Connection, events: list[dict], source: dict) -> None:
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("BEGIN IMMEDIATE")
    try:
        upsert_source(connection, source)
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.execute(
            "DELETE FROM exam_event WHERE source_id=? AND qualification_id=?",
            (OLD_VISUAL_SOURCE_ID, VISUAL_ID),
        )
        connection.executemany(INSERT_EVENT, events)
        connection.execute(
            "UPDATE qualification SET managing_body=?, website=? WHERE id=?",
            ("대한상공회의소", "https://license.korcham.net", COSMETICS_ID),
        )
        connection.commit()
    except Exception:
        connection.rollback()
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DB)
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    source = source_metadata()
    events = official_events()
    connection = sqlite3.connect(args.database, timeout=30)
    try:
        identities = verify_catalog(connection)
        previous = verify_existing(connection)
        if args.do_import:
            import_events(connection, events, source)
        report = {
            "checked_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
            "imported": args.do_import,
            "source_notice_url": NOTICE_URL,
            "source_image_url": IMAGE_URL,
            "source_image_path": str(IMAGE),
            "source_image_sha256": source["sha256"],
            "operator_change_official_url": OPERATOR_CHANGE_URL,
            "operator_change_effective_date": "2024-03-19",
            "operator_change": {
                "qualification_id": COSMETICS_ID,
                "old_managing_body": identities[COSMETICS_ID]["managing_body"],
                "new_managing_body": "대한상공회의소",
                "old_website": identities[COSMETICS_ID]["website"],
                "new_website": "https://license.korcham.net",
            },
            "replaced_existing_visualization_events": previous,
            "event_count": len(events),
            "new_national_professional_events": len(FIXED_ROWS),
            "replaced_visualization_events": len(VISUAL_DATES["written"]) + len(VISUAL_DATES["practical"]),
            "events": [
                {key: e[key] for key in (
                    "id", "qualification_id", "qualification_name", "exam_title", "phase",
                    "registration_start", "registration_end", "exam_start", "result_date",
                )}
                for e in events
            ],
        }
        args.audit_output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"imported": args.do_import, "event_count": len(events),
                          "new_professional_events": len(FIXED_ROWS),
                          "audit": str(args.audit_output)}, ensure_ascii=False))
    finally:
        connection.close()


if __name__ == "__main__":
    main()
