"""Import the published 2027 tree doctor exam plan from KIFDS.

The official timetable is in a PDF notice; the site's short schedule page
still shows 2026. Run without --apply to verify the frozen primary source and
write an audit, or use --apply to insert the two 2027 stages.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import fitz

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
PDF = ROOT / "raw" / "namudr_2027_exam_plan_20261201.pdf"
AUDIT = ROOT / "audit_namudr_tree_doctor_2027.json"
PDF_SHA256 = "040b033574430509658be3c5aeaf2e86c2180b7f5b1f03607ba91b5947c0499e"
PDF_URL = (
    "https://namudr.kifds.or.kr/customer/notice/selectFileDown.do"
    "?atchmnflNo=387&atchmnflSeq=1&boardId=241"
)
NOTICE_URL = "https://namudr.kifds.or.kr/customer/notice/noticeList.do?MENU_ID=G-01-00"
SOURCE_ID = "kifds-tree-doctor-2027-plan"
QUALIFICATION_ID = "NP:나무의사"
PROVIDER = "한국산림재난안전기술공단"

STAGES = (
    {
        "number": 1,
        "phase": "written",
        "phase_raw": "1차 필기",
        "registration_start": "2027-01-04",
        "registration_end": "2027-01-08",
        "exam_date": "2027-02-27",
        "result_date": "2027-04-16",
        "original": ("’27. 1. 4.(월) 09:00", "’27. 1. 8.(금) 18:00",
                     "’27. 2. 27.(토)", "’27. 4. 16.(금)"),
    },
    {
        "number": 2,
        "phase": "practical",
        "phase_raw": "2차 필기 및 실기",
        "registration_start": "2027-05-31",
        "registration_end": "2027-06-04",
        "exam_date": "2027-07-10",
        "result_date": "2027-09-10",
        "original": ("’27. 5. 31.(월) 09:00", "’27. 6. 4.(금) 18:00",
                     "’27. 7. 10.(토)", "’27. 9. 10.(금)"),
    },
)


def verify_pdf() -> None:
    digest = hashlib.sha256(PDF.read_bytes()).hexdigest()
    if digest != PDF_SHA256:
        raise ValueError(f"Official PDF changed: {digest}")
    document = fitz.open(PDF)
    try:
        page = document[0].get_text()
        required = (
            "2027년도 나무의사 자격시험 시행계획",
            "2026년 12월 1일",
            "한국산림재난안전기술공단 이사장",
            "시험 일정",
            "13회",
        )
        for token in (*required, *(s for stage in STAGES for s in stage["original"])):
            if token not in page:
                raise ValueError(f"Official PDF timetable token missing: {token}")
        if "2차 시험 개별 접수" not in page:
            raise ValueError("Separate registration rule missing")
    finally:
        document.close()


def build_event(stage: dict) -> dict:
    number = stage["number"]
    record = {
        "official_pdf_url": PDF_URL,
        "official_notice_url": NOTICE_URL,
        "pdf_sha256": PDF_SHA256,
        "pdf_page": 1,
        "exam_round": 13,
        "exam_stage": number,
        "registration_start": stage["registration_start"],
        "registration_end": stage["registration_end"],
        "registration_start_time": "09:00",
        "registration_end_time": "18:00",
        "exam_date": stage["exam_date"],
        "result_date": stage["result_date"],
        "result_time": "18:00",
        "phase_description": stage["phase_raw"],
        "official_date_tokens": stage["original"],
    }
    event = empty_event(f"{SOURCE_ID}:{number}", SOURCE_ID,
                        number, "나무의사", record)
    event.update(
        source_record_id=f"2027:13:{number}",
        source_record_url=PDF_URL,
        qualification_id=QUALIFICATION_ID,
        qualification_type="국가전문자격",
        exam_title=f"제13회 나무의사 자격시험 {stage['phase_raw']}",
        exam_kind="자격시험",
        round_label="제13회",
        phase=stage["phase"],
        phase_raw=stage["phase_raw"],
        schedule_year="2027",
        schedule_year_basis="official_exam_date",
        registration_start=stage["registration_start"],
        registration_end=stage["registration_end"],
        online_registration_raw=(f"{stage['original'][0]} ~ {stage['original'][1]}"),
        online_registration_start=stage["registration_start"],
        online_registration_end=stage["registration_end"],
        exam_date_raw=stage["original"][2],
        exam_start=stage["exam_date"],
        exam_end=stage["exam_date"],
        result_date=stage["result_date"],
    )
    return event


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DB)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    verify_pdf()
    events = [build_event(stage) for stage in STAGES]
    retrieved = datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds")
    with sqlite3.connect(args.database, timeout=30) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        qualification = connection.execute(
            "SELECT name,family,managing_body FROM qualification WHERE id=?",
            (QUALIFICATION_ID,),
        ).fetchone()
        if qualification != ("나무의사", "national_professional", PROVIDER):
            raise ValueError(f"Unexpected catalog qualification: {qualification}")
        if args.apply:
            with connection:
                connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
                upsert_source(connection, {
                    "id": SOURCE_ID,
                    "title": "2027년도 나무의사 자격시험 시행계획",
                    "provider": PROVIDER,
                    "source_url": PDF_URL,
                    "raw_path": str(PDF.relative_to(ROOT)).replace("\\", "/"),
                    "retrieved_at_kst": retrieved,
                    "source_modified_at": "2026-12-01",
                    "sha256": PDF_SHA256,
                    "rows": len(events),
                })
                for event in events:
                    connection.execute(INSERT_EVENT, event)
    report = {
        "checked_at_kst": retrieved,
        "applied": args.apply,
        "qualification_id": QUALIFICATION_ID,
        "source_url": PDF_URL,
        "source_sha256": PDF_SHA256,
        "events": [
            {k: event[k] for k in ("id", "phase_raw", "registration_start",
                                  "registration_end", "exam_start", "result_date")}
            for event in events
        ],
    }
    AUDIT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                     encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
