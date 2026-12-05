"""Add the official result day to the saved 2027 aquatic-disease exam.

The default run verifies the archived issuer PDF and the existing event, then
writes a review audit only. ``--import`` updates one existing event's result_date.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import fitz


ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "catalog.sqlite3"
RAW = ROOT / "raw" / "seaman_2027_aquatic_disease_exam_notice.pdf"
AUDIT = ROOT / "audit_seaman_aquatic_2027_result.json"
NOTICE_URL = (
    "https://lems.seaman.or.kr/CInformation/Notice/selectNoticeDetail.do?"
    "bbsSubSeq=BSUB_0000002916"
)
PDF_URL = (
    "https://lems.seaman.or.kr/koexam/cmm/file/download/"
    "FILE_NO000000031547220261029054905157.do"
)
PDF_SHA256 = "9098448bd030b28db83c90ca2a6f99e75beb7cbce78f604adb33e8528217664d"
EVENT_ID = "seaman-2027-aquatic-disease-notice:1"
RESULT_DATE = "2027-02-04"
RESULT_TIME_KST = "15:00"


def verify_pdf() -> str:
    raw = RAW.read_bytes()
    if hashlib.sha256(raw).hexdigest() != PDF_SHA256:
        raise ValueError("Archived official aquatic-disease PDF hash mismatch")
    with fitz.open(stream=raw, filetype="pdf") as document:
        if len(document) < 4:
            raise ValueError("Official PDF is shorter than the referenced result page")
        first_page = document[0].get_text()
        result_page = document[3].get_text()
    expected_first = (
        r"2027년도\s*제24회\s*수산질병관리사\s*국가시험.*?"
        r"접수기간\s*:\s*2027\.\s*1\.\s*11\.\(월\)\s*～\s*1\.\s*13\.\(수\).*?"
        r"시행일시\s*:\s*2027\.\s*1\.\s*30\.\(토\)"
    )
    if not re.search(expected_first, first_page, re.S):
        raise ValueError("Qualification, round, registration or exam date changed")
    if not re.search(
        r"합격자\s*발표일시\s*및\s*방법\s*가\.\s*발표일시\s*:\s*"
        r"2027\.\s*2\.\s*4\.\(목\),\s*15:00",
        result_page,
    ):
        raise ValueError("Result date or publication time changed in official PDF")
    return "2027. 2. 4.(목), 15:00"


def get_event(connection: sqlite3.Connection) -> dict:
    connection.row_factory = sqlite3.Row
    row = connection.execute(
        "SELECT * FROM exam_event WHERE id=?", (EVENT_ID,)
    ).fetchone()
    if row is None:
        raise ValueError("Saved 2027 round-24 event is missing")
    return dict(row)


def verify_event(row: dict) -> None:
    expected = {
        "source_id": "seaman-2027-aquatic-disease-notice",
        "source_row": 1,
        "source_record_url": NOTICE_URL,
        "qualification_id": "NP:수산질병관리사",
        "qualification_name": "수산질병관리사",
        "exam_title": "제24회 수산질병관리사 국가시험",
        "round_label": "제24회",
        "phase": "written",
        "schedule_year": "2027",
        "registration_start": "2027-01-11",
        "registration_end": "2027-01-13",
        "exam_start": "2027-01-30",
        "exam_end": "2027-01-30",
    }
    for field, value in expected.items():
        if row[field] != value:
            raise ValueError(f"Saved {field} differs from the official 2027 round")
    if row["result_date"] not in (None, RESULT_DATE):
        raise ValueError("Existing result date conflicts with official PDF")
    if row["result_date_end"] not in (None, RESULT_DATE):
        raise ValueError("Existing result end conflicts with official PDF")


def import_result(connection: sqlite3.Connection) -> bool:
    verify_pdf()
    with connection:
        row = get_event(connection)
        verify_event(row)
        if row["result_date"] == RESULT_DATE:
            return False
        cursor = connection.execute(
            "UPDATE exam_event SET result_date=? "
            "WHERE id=? AND source_id=? AND qualification_id=? AND result_date IS NULL",
            (
                RESULT_DATE,
                EVENT_ID,
                "seaman-2027-aquatic-disease-notice",
                "NP:수산질병관리사",
            ),
        )
        if cursor.rowcount != 1:
            raise ValueError("Expected exactly one previously undated event")
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--import", dest="do_import", action="store_true")
    parser.add_argument("--db", type=Path, default=DATABASE)
    options = parser.parse_args()
    printed_result = verify_pdf()
    if options.do_import:
        with sqlite3.connect(options.db) as connection:
            row = get_event(connection)
            verify_event(row)
            changed = import_result(connection)
    else:
        with sqlite3.connect(f"file:{options.db}?mode=ro", uri=True) as connection:
            row = get_event(connection)
            verify_event(row)
        changed = False
    audit = {
        "checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "event_id": EVENT_ID,
        "qualification_id": "NP:수산질병관리사",
        "round": "2027년도 제24회",
        "phase": "written",
        "existing_registration": [row["registration_start"], row["registration_end"]],
        "existing_exam_date": row["exam_start"],
        "existing_result_date": row["result_date"],
        "verified_result_date": RESULT_DATE,
        "verified_result_time_kst": RESULT_TIME_KST,
        "official_printed_result": printed_result,
        "notice_url": NOTICE_URL,
        "official_pdf_url": PDF_URL,
        "official_pdf_path": RAW.relative_to(ROOT).as_posix(),
        "official_pdf_sha256": PDF_SHA256,
        "official_pdf_page": 4,
        "database_written": changed,
        "write_scope": "Only result_date of the existing event; no exam, registration, round or qualification changes",
    }
    AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"event_id": EVENT_ID, "verified_result_date": RESULT_DATE,
                      "database_written": changed}, ensure_ascii=False))


if __name__ == "__main__":
    main()
