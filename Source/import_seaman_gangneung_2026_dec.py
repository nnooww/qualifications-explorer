"""Import the amended December 2026 Gangneung temporary seafarer exams.

The default command verifies the archived official PDF and writes an audit only.
Use ``--import`` explicitly to write the three announced events to the catalog.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import fitz

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "catalog.sqlite3"
SNAPSHOT = ROOT / "raw/seaman_gangneung_2026_dec_31_32_changed.pdf"
AUDIT = ROOT / "audit_seaman_gangneung_2026_dec.json"
SOURCE_ID = "seaman-gangneung-2026-dec-31-32-amended"
SOURCE_URL = (
    "https://lems.seaman.or.kr/CInformation/Notice/selectNoticeDetail.do?"
    "bbsSubSeq=BSUB_0000002933"
)
ATTACHMENT_URL = (
    "https://lems.seaman.or.kr/koexam/cmm/file/download/"
    "FILE_NO000000031710820261202032918039.do"
)
EXPECTED_SHA256 = "dce6c7a99413cff48fa80bc7c4678b4dacd65bc59ab292d7af33840ea1251852"
KST = timezone(timedelta(hours=9))
REGISTRATION_START = "2026-12-01"
REGISTRATION_END = "2026-12-03"
LOCATION = "강원도립대학교 평생교육원 1층 104호 (강릉시 주문진읍 연주로 270)"
REQUIRED_MARKERS = (
    "제2026-227호",
    "2026.12.8.(화)",
    "3·6급항해사",
    "3·6급기관사",
    "2026.12.9.(수)",
    "소형선박조종사",
    "2026.12.1.(화)",
    "12.3.(목)",
    "시험시행일17:00",
)
EXAMS = (
    {"qualification_id": "NP:항해사", "name": "항해사", "round": "임시 제31회",
     "grade": "3급, 6급 (상선, 어선, 교류)", "exam_date": "2026-12-08",
     "admission_time": "09:30"},
    {"qualification_id": "NP:기관사", "name": "기관사", "round": "임시 제31회",
     "grade": "3급, 6급", "exam_date": "2026-12-08",
     "admission_time": "13:30"},
    {"qualification_id": "NP:소형선박조종사", "name": "소형선박조종사", "round": "임시 제32회",
     "grade": "단일종목", "exam_date": "2026-12-09",
     "admission_time": "09:30"},
)


def validate_notice() -> tuple[dict, ...]:
    raw = SNAPSHOT.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != EXPECTED_SHA256:
        raise ValueError(f"Seafarer notice SHA-256 changed: {digest}")
    with fitz.open(stream=raw, filetype="pdf") as pdf:
        if len(pdf) != 6:
            raise ValueError(f"Unexpected seafarer notice page count: {len(pdf)}")
        text = re.sub(r"\s+", "", pdf[0].get_text() + pdf[1].get_text())
    for marker in REQUIRED_MARKERS:
        if marker not in text:
            raise ValueError(f"Seafarer notice marker missing: {marker}")
    return EXAMS


def build_event(spec: dict, source_row: int) -> dict:
    raw = {
        "official_notice": "한국해양수산연수원 공고 제2026-227호",
        "published_on": "2026-12-02",
        "amends": "2026-11-26 임시 제31회~제32회 시행 공고",
        "grade": spec["grade"],
        "admission_time": spec["admission_time"],
        "result_time": "시험시행일 17:00",
        "registration_closed_on": REGISTRATION_END,
    }
    event = empty_event(f"{SOURCE_ID}:{source_row}", SOURCE_ID, source_row, spec["name"], raw)
    event.update(
        source_record_id="KIMFT-2026-227",
        source_record_url=SOURCE_URL,
        qualification_id=spec["qualification_id"],
        qualification_type="국가전문자격",
        exam_title=f"2026년 해기사 {spec['round']} {spec['name']} {spec['grade']} 필기시험",
        exam_kind="해기사 임시 필기시험 (CBT)",
        round_label=f"{spec['round']}, {spec['grade']}, 강릉",
        phase="written",
        phase_raw="필기시험(CBT)",
        schedule_year="2026",
        schedule_year_basis="official_announcement",
        registration_start=REGISTRATION_START,
        registration_end=REGISTRATION_END,
        online_registration_raw="2026-12-01 10:00 ~ 2026-12-03 18:00",
        online_registration_start=REGISTRATION_START,
        online_registration_end=REGISTRATION_END,
        exam_date_raw=spec["exam_date"],
        exam_start=spec["exam_date"],
        exam_end=spec["exam_date"],
        exam_location=LOCATION,
        result_date=spec["exam_date"],
    )
    return event


def verify_catalog(connection: sqlite3.Connection) -> None:
    for spec in EXAMS:
        identity = connection.execute(
            "SELECT family, name FROM qualification WHERE id=?",
            (spec["qualification_id"],),
        ).fetchone()
        if identity != ("national_professional", spec["name"]):
            raise ValueError(f"Seafarer qualification identity changed: {spec['qualification_id']} {identity}")
        duplicate = connection.execute(
            """SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=?
               AND source_id<>?""",
            (spec["qualification_id"], spec["exam_date"], SOURCE_ID),
        ).fetchone()
        if duplicate:
            raise ValueError(f"Exam already recorded by another source: {duplicate[0]}")


def import_events(connection: sqlite3.Connection) -> dict:
    verify_catalog(connection)
    total_before = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
    old_source_count = connection.execute(
        "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,)
    ).fetchone()[0]
    source = {
        "id": SOURCE_ID,
        "title": "2026년 임시 제31회~제32회 해기사시험 시행 변경 공고",
        "provider": "한국해양수산연수원",
        "source_url": SOURCE_URL,
        "raw_path": str(SNAPSHOT.relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": datetime.fromtimestamp(SNAPSHOT.stat().st_mtime, KST).isoformat(timespec="seconds"),
        "source_modified_at": "2026-12-02",
        "sha256": EXPECTED_SHA256,
        "rows": len(EXAMS),
    }
    with connection:
        upsert_source(connection, source)
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        for row, spec in enumerate(EXAMS, 1):
            connection.execute(INSERT_EVENT, build_event(spec, row))
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise ValueError(f"Foreign-key violation: {violations[:3]}")
        total_after = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
        if total_after != total_before - old_source_count + len(EXAMS):
            raise ValueError("Unexpected exam event count change")
    return {"events_before": total_before, "events_after": total_after,
            "replaced_source_events": old_source_count, "unrelated_events_unchanged": True}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DATABASE)
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    validate_notice()
    outcome = None
    with sqlite3.connect(args.database, timeout=60) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        if args.do_import:
            outcome = import_events(connection)
        else:
            verify_catalog(connection)
    audit = {
        "official_notice_url": SOURCE_URL,
        "official_pdf_url": ATTACHMENT_URL,
        "raw_path": str(SNAPSHOT.relative_to(ROOT)).replace("\\", "/"),
        "sha256": EXPECTED_SHA256,
        "notice_number": "한국해양수산연수원 공고 제2026-227호",
        "published_on": "2026-12-02",
        "supersedes_notice_on": "2026-11-26",
        "registration_start": REGISTRATION_START,
        "registration_end": REGISTRATION_END,
        "exam_location": LOCATION,
        "event_count": len(EXAMS),
        "events": [{"qualification_id": e["qualification_id"], "round": e["round"],
                    "grade": e["grade"], "exam_date": e["exam_date"],
                    "result_date": e["exam_date"], "result_time": "17:00",
                    "admission_time": e["admission_time"]} for e in EXAMS],
        "imported": args.do_import,
        "outcome": outcome,
    }
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "event_count": len(EXAMS),
                      "outcome": outcome}, ensure_ascii=False))


if __name__ == "__main__":
    main()
