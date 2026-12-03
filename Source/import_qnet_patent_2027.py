"""Import the two 2027 patent-attorney exam stages from Q-Net's official plan.

The Q-Net announcement's PDF is pinned because its schedule precedes the
code-specific public API. Run without --apply to validate and review the audit.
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
PDF = ROOT / "raw" / "qnet_2027_patent_attorney.pdf"
AUDIT = ROOT / "audit_qnet_patent_2027.json"
SOURCE_ID = "qnet-2027-patent-attorney-plan"
NOTICE_URL = "https://www.q-net.or.kr/man004.do?ARTL_SEQ=5282728&BOARD_ID=Q001&gId=51&gSite=L&id=man00402"
PDF_SHA256 = "7a9f344270fff5e4fdd40450b742393aa0ce48216e2faf64e0885ed01150c0e7"
QUALIFICATION_ID = "NP:변리사"
QUALIFICATION_CODE = "9737"


def official_schedule() -> list[dict]:
    if hashlib.sha256(PDF.read_bytes()).hexdigest() != PDF_SHA256:
        raise ValueError("Q-Net patent-attorney PDF changed; review its schedule again")
    with fitz.open(PDF) as document:
        if len(document) != 26:
            raise ValueError("Q-Net patent-attorney PDF page count changed")
        title_page = document[0].get_text()
        schedule_page = document[2].get_text()
    if "2027년도 제64회 변리사 국가자격시험 시행계획 공고" not in title_page:
        raise ValueError("Reviewed Q-Net patent-attorney PDF title changed")
    for expected in (
        "2. 시험일정 및 시행지역",
        "1. 11.(월) 09:00",
        "1. 15.(금) 18:00",
        "2. 27.(토)",
        "3. 31.(수)",
        "4. 19.(월) 09:00",
        "4. 23.(금) 18:00",
        "7. 30.(금)",
        "7. 31.(토)",
        "10. 27.(수)",
    ):
        if expected not in schedule_page:
            raise ValueError(f"Reviewed Q-Net patent schedule text changed: {expected}")
    return [
        {
            "stage": 1,
            "registration_start": "2027-01-11",
            "registration_end": "2027-01-15",
            "exam_start": "2027-02-27",
            "exam_end": "2027-02-27",
            "result_date": "2027-03-31",
            "exam_date_raw": "2027. 2. 27.(토)",
        },
        {
            "stage": 2,
            "registration_start": "2027-04-19",
            "registration_end": "2027-04-23",
            "exam_start": "2027-07-30",
            "exam_end": "2027-07-31",
            "result_date": "2027-10-27",
            "exam_date_raw": "2027. 7. 30.(금) ~ 7. 31.(토)",
        },
    ]


def build_events(connection: sqlite3.Connection) -> list[dict]:
    matches = connection.execute(
        "SELECT q.id FROM qualification q JOIN qnet_catalog_map m "
        "ON m.qualification_id=q.id WHERE q.id=? AND q.family='national_professional' "
        "AND q.name='변리사' AND m.qnet_code=?",
        (QUALIFICATION_ID, QUALIFICATION_CODE),
    ).fetchall()
    if matches != [(QUALIFICATION_ID,)]:
        raise ValueError("Q-Net patent-attorney catalog mapping is absent or ambiguous")
    result = []
    for schedule in official_schedule():
        stage = schedule["stage"]
        event = empty_event(
            f"{SOURCE_ID}:{stage}", SOURCE_ID, stage, "변리사",
            {"official_notice": NOTICE_URL, "pdf_sha256": PDF_SHA256,
             "pdf_schedule_page": 3, **schedule},
        )
        event.update(
            source_record_id=f"Q-Net:2026-166:64:{stage}",
            source_record_url=NOTICE_URL,
            qualification_id=QUALIFICATION_ID,
            qualification_code=QUALIFICATION_CODE,
            qualification_type="국가전문자격",
            exam_title="2027년도 제64회 변리사 국가자격시험",
            exam_kind="국가전문자격시험",
            round_label=f"제64회 {stage}차",
            phase="written",
            phase_raw=f"{stage}차 필기",
            schedule_year="2027",
            schedule_year_basis="official_announcement",
            registration_start=schedule["registration_start"],
            registration_end=schedule["registration_end"],
            exam_date_raw=schedule["exam_date_raw"],
            exam_start=schedule["exam_start"],
            exam_end=schedule["exam_end"],
            result_date=schedule["result_date"],
        )
        result.append(event)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    with sqlite3.connect(DB, timeout=30) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        events = build_events(connection)
        report = {
            "source_id": SOURCE_ID,
            "official_notice": NOTICE_URL,
            "pdf_sha256": PDF_SHA256,
            "qualification_id": QUALIFICATION_ID,
            "events": [{key: event[key] for key in (
                "id", "round_label", "registration_start", "registration_end",
                "exam_start", "exam_end", "result_date")}
                for event in events],
            "applied": args.apply,
        }
        if args.apply:
            with connection:
                upsert_source(connection, {
                    "id": SOURCE_ID,
                    "title": "Q-Net 2027년도 제64회 변리사 국가자격시험 시행계획",
                    "provider": "한국산업인력공단",
                    "source_url": NOTICE_URL,
                    "raw_path": str(PDF.relative_to(ROOT)).replace("\\", "/"),
                    "retrieved_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
                    "source_modified_at": "2026-11-20",
                    "sha256": PDF_SHA256,
                    "rows": len(events),
                })
                connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
                connection.executemany(INSERT_EVENT, events)
        AUDIT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
