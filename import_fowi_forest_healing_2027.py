"""Import 2027 forest-healing counselor grades from the agency's notice PDF."""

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
PDF = ROOT / "raw" / "fowi_forest_healing_2027.pdf"
AUDIT = ROOT / "audit_fowi_forest_healing_2027.json"
SOURCE_ID = "fowi-forest-healing-2027"
OFFICIAL_URL = "https://license.fowi.or.kr/index.do"
MIRROR_PDF_URL = "https://lifepartner.hsc.ac.kr/lifepartner/info/notice.do?articleNo=221034&attachNo=201937&mode=download"
PDF_SHA256 = "c941eefd2ddf411693d4fca0c43aac86b230a23828862e003c21bcdff10d6602"
QUALIFICATION_ID = "NP:산림치유지도사"


def verified_notice() -> None:
    if hashlib.sha256(PDF.read_bytes()).hexdigest() != PDF_SHA256:
        raise ValueError("Forest-healing announcement PDF changed")
    with fitz.open(PDF) as document:
        if len(document) != 7:
            raise ValueError("Forest-healing PDF page count changed")
        pages = [document[index].get_text() for index in (0, 1, 2)]
    expected = (
        (0, "한국산림복지진흥원공고제2026-196호"),
        (0, "’26. 12. 4.(금) 10:00 ∼12. 13.(일) 18:00"),
        (1, "2027년1월23일(토)"),
        (1, "2급"), (1, "1급"),
        (2, "’27. 2. 24.(수) 15:00"),
    )
    for page, text in expected:
        if text not in pages[page]:
            raise ValueError(f"Forest-healing PDF text changed: {text}")


def make_events() -> list[dict]:
    output = []
    for index, (grade, time) in enumerate((("2급", "11:00"), ("1급", "15:30")), 1):
        event = empty_event(
            f"{SOURCE_ID}:{grade}", SOURCE_ID, index, "산림치유지도사",
            {"official_site": OFFICIAL_URL, "pdf_mirror": MIRROR_PDF_URL,
             "pdf_sha256": PDF_SHA256, "grade": grade,
             "schedule_page": 2, "registration_page": 1, "result_page": 3},
        )
        event.update(
            source_record_id=f"한국산림복지진흥원:2026-196:{grade}",
            source_record_url=OFFICIAL_URL,
            qualification_id=QUALIFICATION_ID,
            qualification_type="국가전문자격",
            exam_title="2027년 산림치유지도사 평가시험",
            exam_kind="자격평가시험", round_label=grade,
            phase="written", phase_raw="선택형 필기 평가시험",
            schedule_year="2027", schedule_year_basis="official_announcement",
            registration_start="2026-12-04", registration_end="2026-12-13",
            exam_date_raw="2027년 1월 23일(토)",
            exam_start="2027-01-23", exam_end="2027-01-23",
            exam_start_time=time,
            exam_location="대전 문정중학교",
            result_date="2027-02-24",
        )
        output.append(event)
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    verified_notice()
    events = make_events()
    report = {
        "source_id": SOURCE_ID, "official_site": OFFICIAL_URL,
        "pdf_mirror_url": MIRROR_PDF_URL,
        "provenance_note": "The PDF is authored by the Korea Forest Welfare Institute (notice 2026-196); its byte-for-byte snapshot was obtained from a university training center because direct automated requests to the issuing site disconnected.",
        "pdf_sha256": PDF_SHA256, "qualification_id": QUALIFICATION_ID,
        "events": [
            {key: event[key] for key in ("id", "round_label", "registration_start", "registration_end", "exam_start", "result_date")}
            for event in events
        ],
        "applied": args.apply,
    }
    if args.apply:
        with sqlite3.connect(DB, timeout=30) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            if connection.execute("SELECT name FROM qualification WHERE id=?", (QUALIFICATION_ID,)).fetchone() != ("산림치유지도사",):
                raise ValueError("Forest-healing national qualification is absent or changed")
            with connection:
                upsert_source(connection, {
                    "id": SOURCE_ID, "title": "2027년 산림치유지도사 평가시험 시행 공고",
                    "provider": "한국산림복지진흥원", "source_url": OFFICIAL_URL,
                    "raw_path": str(PDF.relative_to(ROOT)).replace("\\", "/"),
                    "retrieved_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
                    "source_modified_at": "2026-11-11", "sha256": PDF_SHA256,
                    "rows": len(events),
                })
                connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
                connection.executemany(INSERT_EVENT, events)
    AUDIT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
