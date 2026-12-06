"""Import only the 2026 기술거래사 등록교육 재시험's exact published date.

The official calendar gives no exact date for the initial completion exam and
no result date or separate retest registration window. These stay null.
Without --import, only source validation and an audit file are produced.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import audit_technical_trader_held_20261206_agent as source_audit
from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw"
AUDIT = ROOT / "audit_technical_trader_retest_2026_20261206_agent.json"
QID = source_audit.QID
SID = "kttaa-technical-trader-registration-retest-2026-agent"
NOTICE_URL = source_audit.SOURCES["notice"][0]
HWP_URL, HWP_FILE, HWP_SHA = source_audit.SOURCES["calendar_hwp"]
KST = timezone(timedelta(hours=9))


def build_event() -> dict:
    finding = source_audit.validate()
    if finding["eligible_retest_events"] != 1:
        raise ValueError("Retest is not independently verified")
    official_row = finding["retest_calendar_entry"]
    if official_row[0] != "등록교육 재시험" or "‘26 . 11. 5.(목)" not in official_row[1]:
        raise ValueError(f"Official retest row changed: {official_row}")
    if "온라인교육센터 (비대면 실시간)" not in official_row[2]:
        raise ValueError("Official retest venue changed")
    event = empty_event(f"{SID}:1", SID, 1, "기술거래사", {
        "official_calendar_title": "‘26 년 기술거래사 등록교육 일정 안내",
        "official_row": official_row,
        "scope": "2026년 기술거래사 등록교육 재시험; 특정 1~4차 교육 기수는 원본에서 지정하지 않음",
        "separate_retest_registration": "공개 자료에서 확인되지 않음",
        "retest_result_announcement": "공개 자료에서 확인되지 않음",
        "initial_completion_exam": "정확한 일자 미게시; 별도 이벤트로 생성하지 않음",
    })
    event.update(
        source_record_id="KTTAA-2026-registration-course-retest-2026-11-05",
        source_record_url=NOTICE_URL,
        qualification_id=QID, qualification_type="국가전문자격",
        exam_title="2026년 기술거래사 등록교육 재시험",
        exam_kind="등록교육 재시험", round_label="2026년 등록교육 재시험",
        phase="unspecified", phase_raw="등록교육 재시험",
        schedule_year="2026", schedule_year_basis="official_announcement",
        exam_date_raw=official_row[1], exam_start="2026-11-05", exam_end="2026-11-05",
        exam_location="온라인교육센터 (비대면 실시간)",
    )
    return event


def import_event(connection: sqlite3.Connection, event: dict) -> dict:
    connection.execute("PRAGMA foreign_keys=ON")
    identity = connection.execute(
        "SELECT family,name,managing_body FROM qualification WHERE id=?", (QID,)
    ).fetchone()
    expected = (
        "national_professional", "기술거래사",
        "한국산업기술진흥원(한국기술거래사회)",
    )
    if identity != expected:
        raise ValueError(f"Qualification identity changed: {identity}")
    duplicate = connection.execute(
        "SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=? "
        "AND exam_title=? AND source_id<>?",
        (QID, event["exam_start"], event["exam_title"], SID),
    ).fetchone()
    if duplicate:
        raise ValueError(f"Another source already owns this retest: {duplicate[0]}")
    before = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
    replaced = connection.execute("SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SID,)).fetchone()[0]
    source_file = RAW / HWP_FILE
    source = {
        "id": SID,
        "title": "2026년 기술거래사 등록교육 일정표 (11월 5일 재시험)",
        "provider": "한국기술거래사회", "source_url": NOTICE_URL,
        "raw_path": f"raw/{HWP_FILE}",
        "retrieved_at_kst": datetime.fromtimestamp(source_file.stat().st_mtime, KST).isoformat(timespec="seconds"),
        "source_modified_at": "2026-03-31", "sha256": HWP_SHA, "rows": 1,
    }
    with connection:
        upsert_source(connection, source)
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SID,))
        connection.execute(INSERT_EVENT, event)
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("Foreign-key violation")
        after = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
        if after != before - replaced + 1:
            raise ValueError("Unexpected event count")
    return {"before": before, "after": after, "replaced": replaced}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    event = build_event()
    outcome = None
    if args.do_import:
        with sqlite3.connect(args.database, timeout=60) as connection:
            outcome = import_event(connection, event)
    audit = {
        "qualification_id": QID, "source_id": SID,
        "event": {key: event[key] for key in (
            "exam_title", "exam_kind", "round_label", "phase", "phase_raw",
            "registration_start", "registration_end", "exam_start", "exam_end",
            "result_date", "exam_location",
        )},
        "official_notice_url": NOTICE_URL,
        "official_hwp_url": HWP_URL,
        "official_hwp_raw_path": f"raw/{HWP_FILE}", "official_hwp_sha256": HWP_SHA,
        "calendar_row": source_audit.validate()["retest_calendar_entry"],
        "initial_exam_date_inferred": False,
        "retest_registration_or_result_inferred": False,
        "cohort_scope": "2026년 등록교육; 원본은 특정 1~4차 교육 기수를 지정하지 않음",
        "imported": args.do_import, "outcome": outcome,
    }
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"qualification_id": QID, "exam_start": event["exam_start"],
                      "retest_only": True, "imported": args.do_import, "outcome": outcome}, ensure_ascii=True))


if __name__ == "__main__":
    main()
