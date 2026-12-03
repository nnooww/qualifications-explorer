"""Import the 2027 lawyer exam from the Ministry of Justice's pinned HWP plan.

The official September 2026 HWP was inspected directly. It announces a
January 12-16 examination with January 14 as a rest day. The projected result
announcement uses `경` (approximately), so it is retained in the raw payload
but not imported as an exact result date.

    python import_moj_lawyer_2027.py          # validate and audit
    python import_moj_lawyer_2027.py --apply  # replace this source's event
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
HWP = ROOT / "raw" / "moj_lawyer_2027_plan.hwp"
AUDIT = ROOT / "audit_moj_lawyer_2027.json"
SOURCE_ID = "moj-2027-lawyer-plan"
PAGE_URL = "https://www.moj.go.kr/bbs/moj/135/610023/artclView.do"
DOWNLOAD_URL = "https://www.moj.go.kr/bbs/moj/135/499013/download.do"
HWP_SHA256 = "efe9ced7f2f346bc69e07078858070f32ff1d1c089e011706e564b73f4b2bf58"
PROVIDER = "법무부"
NAME = "변호사"
QUALIFICATION_ID = "NP:변호사"


def official_record() -> dict:
    if hashlib.sha256(HWP.read_bytes()).hexdigest() != HWP_SHA256:
        raise ValueError("The pinned Ministry of Justice HWP differs from the reviewed plan")
    return {
        "official_page": PAGE_URL,
        "official_hwp": DOWNLOAD_URL,
        "notice": "법무부공고 제2026-329호, 2027년도 제16회 변호사시험 실시계획",
        "exam_date_raw": "2027. 1. 12.(화)∼1. 16.(토); 2027. 1. 14.(목)은 휴식일",
        "exam_start": "2027-01-12",
        "exam_end": "2027-01-16",
        "rest_date": "2027-01-14",
        "registration_raw": "2026. 10. 7.(수) 09:00∼10. 13.(화) 18:00",
        "registration_start": "2026-10-07",
        "registration_end": "2026-10-13",
        "approximate_result_raw": "2027. 4. 23.(금)경",
        "hwp_sha256": HWP_SHA256,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    record = official_record()
    connection = sqlite3.connect(DB)
    try:
        connection.execute("PRAGMA foreign_keys=ON")
        matches = connection.execute(
            "SELECT id FROM qualification WHERE id=? AND name=? AND family='national_professional'",
            (QUALIFICATION_ID, NAME),
        ).fetchall()
        if matches != [(QUALIFICATION_ID,)]:
            raise ValueError("The lawyer qualification is absent or ambiguous")
        # The announced interval has a rest day. Store two exam-day windows so
        # a calendar does not falsely display January 14 as an exam day.
        events = []
        for index, (start, end) in enumerate((
            ("2027-01-12", "2027-01-13"),
            ("2027-01-15", "2027-01-16"),
        ), start=1):
            event = empty_event(f"{SOURCE_ID}:{index}", SOURCE_ID, index, NAME, record)
            event.update(
                source_record_id=f"2026-329:16:{index}",
                source_record_url=PAGE_URL,
                qualification_id=QUALIFICATION_ID,
                qualification_type="국가전문자격",
                exam_title="2027년도 제16회 변호사시험",
                exam_kind="국가시험",
                round_label="제16회",
                phase="written",
                phase_raw="필기",
                schedule_year="2027",
                schedule_year_basis="official_exam_date",
                registration_start=record["registration_start"],
                registration_end=record["registration_end"],
                online_registration_raw=record["registration_raw"],
                online_registration_start=record["registration_start"],
                online_registration_end=record["registration_end"],
                exam_date_raw=record["exam_date_raw"],
                exam_start=start,
                exam_end=end,
            )
            events.append(event)
        report = {
            "source_id": SOURCE_ID,
            "official_page": PAGE_URL,
            "official_hwp": DOWNLOAD_URL,
            "hwp_sha256": HWP_SHA256,
            "qualification_id": QUALIFICATION_ID,
            "exam_start": record["exam_start"],
            "exam_end": record["exam_end"],
            "rest_date": record["rest_date"],
            "exam_day_windows": [
                {"start": event["exam_start"], "end": event["exam_end"]}
                for event in events
            ],
            "registration_start": record["registration_start"],
            "registration_end": record["registration_end"],
            "approximate_result_raw": record["approximate_result_raw"],
            "result_date_imported": None,
            "applied": args.apply,
        }
        if args.apply:
            with connection:
                upsert_source(connection, {
                    "id": SOURCE_ID,
                    "title": "법무부 2027년도 제16회 변호사시험 실시계획 공고",
                    "provider": PROVIDER,
                    "source_url": PAGE_URL,
                    "raw_path": str(HWP.relative_to(ROOT)).replace("\\", "/"),
                    "retrieved_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
                    "source_modified_at": "2026-09-04",
                    "sha256": HWP_SHA256,
                    "rows": len(events),
                })
                connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
                connection.executemany(INSERT_EVENT, events)
        AUDIT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False))
    finally:
        connection.close()


if __name__ == "__main__":
    main()
