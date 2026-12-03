"""Import the 13th wood-education specialist evaluation from its official PDF."""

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
PDF = ROOT / "raw" / "winz_wood_education_2026_13.pdf"
AUDIT = ROOT / "audit_winz_wood_education_2026_13.json"
SOURCE_ID = "winz-wood-education-2026-13"
NOTICE_URL = "https://winz.forest.go.kr/usr/edu/tem/selectTmbrEdctnNticMtterDtl.do?twbbsId=1351"
PDF_URL = "https://winz.forest.go.kr/com/fm/innorixDownlaod.do?attchFileId=fb2a61e3-37f1-41ea-bc1a-687f0d35c9a9"
PDF_SHA256 = "5a9e9c45575547ef1dc0750abb704e6aaef5c3b73490f0ef3753d868e20f5132"
QUALIFICATION_ID = "NP:목재교육전문가"


def verified_notice() -> None:
    if hashlib.sha256(PDF.read_bytes()).hexdigest() != PDF_SHA256:
        raise ValueError("Official wood education PDF changed")
    with fitz.open(PDF) as document:
        if len(document) != 8:
            raise ValueError("Official wood education PDF page count changed")
        first, second = document[0].get_text(), document[1].get_text()
    for page, expected in (
        (first, "목재문화진흥회 공고 제2026-59호"),
        (first, "제13회 목재교육 전문과정 평가시험 시행 공고"),
        (first, "시험일자: ’26. 12. 5.(토)"),
        (first, "15:00~16:30"),
        (second, "접수기간: ’26. 11. 5.(목) ~ 11. 26.(목) 17:00까지"),
        (second, "합격자 발표일(예정): ’26. 12. 15.(화)"),
    ):
        if expected not in page:
            raise ValueError(f"Official wood education PDF field changed: {expected}")


def build_event() -> dict:
    event = empty_event(
        f"{SOURCE_ID}:13", SOURCE_ID, 1, "목재교육전문가",
        {"notice_url": NOTICE_URL, "pdf_url": PDF_URL,
         "pdf_sha256": PDF_SHA256, "notice_number": "2026-59", "round": 13},
    )
    event.update(
        source_record_id="목재문화진흥회:2026-59:13", source_record_url=NOTICE_URL,
        qualification_id=QUALIFICATION_ID, qualification_type="국가전문자격",
        exam_title="제13회 목재교육 전문과정 평가시험",
        exam_kind="자격평가시험", round_label="제13회",
        phase="written", phase_raw="선택형 평가시험",
        schedule_year="2026", schedule_year_basis="official_announcement",
        registration_start="2026-11-05", registration_end="2026-11-26",
        online_registration_raw="2026-11-05~2026-11-26 17:00",
        online_registration_start="2026-11-05", online_registration_end="2026-11-26",
        exam_date_raw="2026. 12. 5.(토)",
        exam_start="2026-12-05", exam_end="2026-12-05", exam_start_time="15:00",
        exam_location="OCC 오송컨벤션센터 대회의실(4층)",
        result_date="2026-12-15",
    )
    return event


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    verified_notice()
    event = build_event()
    report = {
        "source_id": SOURCE_ID, "status": "published_and_imported" if args.apply else "verified_not_applied",
        "official_notice_url": NOTICE_URL, "official_pdf_url": PDF_URL,
        "official_notice_date": "2026-11-05", "pdf_sha256": PDF_SHA256,
        "qualification_id": QUALIFICATION_ID,
        "event": {key: event[key] for key in (
            "id", "registration_start", "registration_end", "exam_start",
            "exam_start_time", "exam_location", "result_date")},
        "caveat": "The result date is labelled 예정 in the official notice and may change.",
    }
    if args.apply:
        with sqlite3.connect(DB, timeout=30) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            if connection.execute(
                "SELECT id,name,family FROM qualification WHERE id=?", (QUALIFICATION_ID,)
            ).fetchone() != (QUALIFICATION_ID, "목재교육전문가", "national_professional"):
                raise ValueError("Catalog identity changed")
            if connection.execute(
                "SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=? AND source_id<>? LIMIT 1",
                (QUALIFICATION_ID, "2026-12-05", SOURCE_ID),
            ).fetchone():
                raise ValueError("Another source already supplies this exam date")
            with connection:
                upsert_source(connection, {
                    "id": SOURCE_ID, "title": "제13회 목재교육 전문과정 평가시험 시행 공고",
                    "provider": "목재문화진흥회", "source_url": NOTICE_URL,
                    "raw_path": str(PDF.relative_to(ROOT)).replace("\\", "/"),
                    "retrieved_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
                    "source_modified_at": "2026-11-05", "sha256": PDF_SHA256, "rows": 1,
                })
                connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
                connection.execute(INSERT_EVENT, event)
    AUDIT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
