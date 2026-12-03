"""Import the published 2027 physician specialist exam from KAMS's PDF."""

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
PDF = ROOT / "raw" / "kams_specialist_2027_70.pdf"
AUDIT = ROOT / "audit_kams_specialist_2027.json"
SOURCE_ID = "kams-2027-physician-specialist"
NOTICE_URL = "https://exam.kams.or.kr/bbs/?code=notice_a&mode=view&number=159"
PDF_SHA256 = "76b8e348d7529baeba64fc7bdf2addd1433ac22db8488b9522411036aa2d8369"
QUALIFICATION_ID = "NP:전문의"


def verified_pdf() -> None:
    if hashlib.sha256(PDF.read_bytes()).hexdigest() != PDF_SHA256:
        raise ValueError("KAMS specialist PDF changed; inspect and update its dates")
    with fitz.open(PDF) as document:
        if len(document) != 6:
            raise ValueError("KAMS specialist PDF page count changed")
        title = document[0].get_text()
        schedule = document[1].get_text()
        registration = document[2].get_text()
        results = document[4].get_text()
    for text, expected in (
        (title, "2027년도 제70차 의사 전문의 자격시험 공고"),
        (schedule, "2027. 1. 27(수) 13:00"),
        (schedule, "2027. 2. 1(월) 13:00"),
        (schedule, "2027. 2. 5(금) ~ 2. 16(화)"),
        (registration, "2026. 11. 12(목) 10:00 ~ 11. 25(수) 17:00"),
        (results, "2027. 2.  4(목) 11:00"),
        (results, "2027. 2. 19(금) 11:00"),
    ):
        if expected not in text:
            raise ValueError(f"KAMS specialist PDF schedule text changed: {expected}")


def build_events() -> list[dict]:
    rows = [
        ("first-group-1", "1차 필기 1그룹", "written", "2027-01-27", "2027-01-27", "2027-02-04", "13:00", "삼육대학교, 한국삼육중·고등학교"),
        ("first-group-2", "1차 필기 2그룹", "written", "2027-02-01", "2027-02-01", "2027-02-04", "13:00", "삼육대학교, 한국삼육중·고등학교"),
        ("second", "2차 실기 및 구술", "practical_or_oral", "2027-02-05", "2027-02-16", "2027-02-19", None, "전문과목 지정 시험장"),
    ]
    output = []
    for line, (slug, label, phase, exam_start, exam_end, result, time, location) in enumerate(rows, 1):
        event = empty_event(
            f"{SOURCE_ID}:{slug}", SOURCE_ID, line, "전문의",
            {"notice_url": NOTICE_URL, "pdf_sha256": PDF_SHA256,
             "pdf_schedule_page": 2, "pdf_registration_page": 3,
             "pdf_results_page": 5, "category": "의사 전문의",
             "round": label, "exam_start": exam_start,
             "exam_end": exam_end, "result_date": result},
        )
        event.update(
            source_record_id=f"KAMS:2027:70:{slug}", source_record_url=NOTICE_URL,
            qualification_id=QUALIFICATION_ID, qualification_type="국가전문자격",
            exam_title="2027년도 제70차 의사 전문의 자격시험",
            exam_kind="의사 전문의 자격시험", round_label=label,
            phase=phase, phase_raw=label, schedule_year="2027",
            schedule_year_basis="official_announcement",
            registration_start="2026-11-12", registration_end="2026-11-25",
            exam_date_raw=exam_start if exam_start == exam_end else f"{exam_start}~{exam_end}",
            exam_start=exam_start, exam_end=exam_end,
            exam_start_time=time, exam_location=location, result_date=result,
        )
        output.append(event)
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    verified_pdf()
    events = build_events()
    report = {
        "source_id": SOURCE_ID, "official_notice": NOTICE_URL,
        "pdf_sha256": PDF_SHA256, "qualification_id": QUALIFICATION_ID,
        "scope_note": "The notice is for physician specialist exams, not dental or Korean-medicine specialist exams.",
        "second_stage_note": "The PDF gives only the 2027-02-05 through 2027-02-16 window; specialty-specific dates and venues are to be announced separately.",
        "events": [
            {key: event[key] for key in ("id", "round_label", "registration_start", "registration_end", "exam_start", "exam_end", "result_date")}
            for event in events
        ],
        "applied": args.apply,
    }
    if args.apply:
        with sqlite3.connect(DB, timeout=30) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            if connection.execute("SELECT name FROM qualification WHERE id=?", (QUALIFICATION_ID,)).fetchone() != ("전문의",):
                raise ValueError("National specialist qualification is absent or changed")
            with connection:
                upsert_source(connection, {
                    "id": SOURCE_ID,
                    "title": "대한의학회 2027년도 제70차 의사 전문의 자격시험 공고",
                    "provider": "대한의학회", "source_url": NOTICE_URL,
                    "raw_path": str(PDF.relative_to(ROOT)).replace("\\", "/"),
                    "retrieved_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
                    "source_modified_at": "2026-11-10", "sha256": PDF_SHA256,
                    "rows": len(events),
                })
                connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
                connection.executemany(INSERT_EVENT, events)
    AUDIT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
