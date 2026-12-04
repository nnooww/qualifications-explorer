"""Import the official additional 2026 ship safety manager exam round.

The default command verifies the archived issuer PDF and writes an audit only.
Pass ``--import`` to write the two announced stages to the catalog.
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
SNAPSHOT = ROOT / "raw/seaman_safety_manager_2026_round3_notice.pdf"
NOTICE_HTML = ROOT / "raw/seaman_safety_manager_2026_round3_notice.html"
AUDIT = ROOT / "audit_seaman_safety_manager_2026_round3.json"
SOURCE_ID = "seaman-safety-manager-2026-round-3-additional"
QUALIFICATION_ID = "NP:선박안전관리사"
QUALIFICATION_NAME = "선박안전관리사"
SOURCE_URL = (
    "https://lems.seaman.or.kr/CInformation/Notice/selectNoticeDetail.do?"
    "bbsSubSeq=BSUB_0000002892"
)
ATTACHMENT_URL = (
    "https://lems.seaman.or.kr/koexam/cmm/file/download/"
    "FILE_NO000000031172420260904105516607.do"
)
PDF_SHA256 = "44ced15f96bdaf7eb4583c310351a40a23152d849f346d4be65e682abce22c4e"
KST = timezone(timedelta(hours=9))
REGISTRATION_START = "2026-11-02"
REGISTRATION_END = "2026-11-03"

STAGES = (
    {
        "phase": "written", "phase_raw": "필기시험(CBT), 2급 및 3급",
        "grade": "2급, 3급", "exam_date": "2026-12-05",
        "exam_start_time": "10:00", "result_date": "2026-12-05",
        "location": "부산 한국해양수산연수원, 인천사무실, 목포해양대학교 (지역별 시험장 확인)",
    },
    {
        "phase": "practical_or_oral", "phase_raw": "면접시험, 2급",
        "grade": "2급", "exam_date": "2026-12-08",
        "exam_start_time": "10:00", "result_date": "2026-12-09",
        "location": "부산 한국해양수산연수원, 인천사무실, 목포분원 (개별 안내 확인)",
    },
)


def validate_notice() -> None:
    raw = SNAPSHOT.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != PDF_SHA256:
        raise ValueError(f"Ship safety manager notice SHA-256 changed: {digest}")
    with fitz.open(stream=raw, filetype="pdf") as pdf:
        if len(pdf) != 24:
            raise ValueError(f"Unexpected ship safety manager PDF page count: {len(pdf)}")
        first = re.sub(r"\s+", "", pdf[0].get_text())
        results = re.sub(r"\s+", "", pdf[9].get_text())
    for marker in (
        "제2026-180호", "제3회선박안전관리사", "11.2.(월)",
        "11.3.(화)", "12.5.(토)", "12.8.(화)",
        "2급", "3급", "CBT", "기존필기합격자응시불가",
    ):
        if marker not in first:
            raise ValueError(f"Ship safety manager notice marker missing: {marker}")
    for marker in ("필기시험:2026.12.5.(토)17:00", "면접시험:2026.12.9.(수)17:00"):
        if marker not in results:
            raise ValueError(f"Ship safety manager result marker missing: {marker}")


def build_event(stage: dict, source_row: int) -> dict:
    raw = {
        "notice_number": "한국해양수산연수원 공고 제2026-180호",
        "notice_dated": "2026-09-03",
        "web_posted": "2026-09-04",
        "grade": stage["grade"],
        "exam_start_time": stage["exam_start_time"],
        "result_time": "17:00",
        "registration": "2026-11-02 10:00 ~ 2026-11-03 18:00",
        "oral_eligibility": "2급은 당회 필기시험과 면접시험 동시 지원자만 응시 가능",
        "official_pdf_url": ATTACHMENT_URL,
    }
    event = empty_event(
        f"{SOURCE_ID}:{stage['phase']}", SOURCE_ID, source_row,
        QUALIFICATION_NAME, raw,
    )
    event.update(
        source_record_id="KIMFT-2026-180",
        source_record_url=SOURCE_URL,
        qualification_id=QUALIFICATION_ID,
        qualification_type="국가전문자격",
        exam_title=f"2026년 제3회 선박안전관리사 {stage['grade']} {stage['phase_raw']}",
        exam_kind="선박안전관리사 자격시험 추가개설",
        round_label=f"제3회, {stage['grade']}",
        phase=stage["phase"],
        phase_raw=stage["phase_raw"],
        schedule_year="2026",
        schedule_year_basis="official_announcement",
        registration_start=REGISTRATION_START,
        registration_end=REGISTRATION_END,
        online_registration_raw="2026-11-02 10:00 ~ 2026-11-03 18:00",
        online_registration_start=REGISTRATION_START,
        online_registration_end=REGISTRATION_END,
        exam_date_raw=f"{stage['exam_date']} 10:00~",
        exam_start=stage["exam_date"],
        exam_end=stage["exam_date"],
        exam_start_time=stage["exam_start_time"],
        exam_location=stage["location"],
        result_date=stage["result_date"],
    )
    return event


def verify_catalog(connection: sqlite3.Connection) -> None:
    identity = connection.execute(
        "SELECT family, name, managing_body FROM qualification WHERE id=?",
        (QUALIFICATION_ID,),
    ).fetchone()
    if identity != ("national_professional", QUALIFICATION_NAME, "한국해양수산연수원"):
        raise ValueError(f"Ship safety manager qualification identity changed: {identity}")
    for stage in STAGES:
        duplicate = connection.execute(
            """SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=?
               AND phase=? AND source_id<>?""",
            (QUALIFICATION_ID, stage["exam_date"], stage["phase"], SOURCE_ID),
        ).fetchone()
        if duplicate:
            raise ValueError(f"Exam already recorded by another source: {duplicate[0]}")


def import_events(connection: sqlite3.Connection) -> dict:
    validate_notice()
    verify_catalog(connection)
    total_before = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
    old_count = connection.execute(
        "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,)
    ).fetchone()[0]
    source = {
        "id": SOURCE_ID,
        "title": "2026년 제3회 선박안전관리사 자격시험 실시계획 공고(추가)",
        "provider": "한국해양수산연수원",
        "source_url": SOURCE_URL,
        "raw_path": str(SNAPSHOT.relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": datetime.fromtimestamp(SNAPSHOT.stat().st_mtime, KST).isoformat(timespec="seconds"),
        "source_modified_at": "2026-09-04",
        "sha256": PDF_SHA256,
        "rows": len(STAGES),
    }
    with connection:
        upsert_source(connection, source)
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(
            INSERT_EVENT, [build_event(stage, row) for row, stage in enumerate(STAGES, 1)]
        )
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise ValueError(f"Foreign-key violation: {violations[:3]}")
        total_after = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
        if total_after != total_before - old_count + len(STAGES):
            raise ValueError("Unexpected exam event count change")
    return {
        "events_before": total_before, "events_after": total_after,
        "replaced_source_events": old_count, "unrelated_events_unchanged": True,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DATABASE)
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    validate_notice()
    if args.do_import:
        with sqlite3.connect(args.database, timeout=60) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            outcome = import_events(connection)
    else:
        with sqlite3.connect(f"file:{args.database}?mode=ro", uri=True) as connection:
            verify_catalog(connection)
        outcome = None
    audit = {
        "official_notice_url": SOURCE_URL,
        "official_pdf_url": ATTACHMENT_URL,
        "raw_pdf_path": str(SNAPSHOT.relative_to(ROOT)).replace("\\", "/"),
        "pdf_sha256": PDF_SHA256,
        "raw_html_path": str(NOTICE_HTML.relative_to(ROOT)).replace("\\", "/"),
        "html_sha256": hashlib.sha256(NOTICE_HTML.read_bytes()).hexdigest(),
        "notice_number": "한국해양수산연수원 공고 제2026-180호",
        "notice_dated": "2026-09-03",
        "web_posted": "2026-09-04",
        "qualification_id": QUALIFICATION_ID,
        "registration_start": REGISTRATION_START,
        "registration_end": REGISTRATION_END,
        "events": [
            {"phase": stage["phase"], "grade": stage["grade"],
             "exam_date": stage["exam_date"], "exam_start_time": stage["exam_start_time"],
             "result_date": stage["result_date"], "result_time": "17:00"}
            for stage in STAGES
        ],
        "oral_eligibility": "2급은 당회 필기시험과 면접시험 동시 지원자만 응시 가능",
        "imported": args.do_import,
        "outcome": outcome,
    }
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "event_count": len(STAGES),
                      "outcome": outcome}, ensure_ascii=False))


if __name__ == "__main__":
    main()
