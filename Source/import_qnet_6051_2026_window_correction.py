"""Correct only the 2026 round-4 practical window for Q-Net item 6051.

The Q-Net page publishes a *range* in which individual practical appointments
occur. 2026-12-05 is the end of that range, not a nationwide single exam day.
Without --import this command only verifies the archived official page and DB.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from pathlib import Path

from audit_qnet_11_no_future_20261205 import calendar_text


ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "catalog.sqlite3"
RAW = ROOT / "raw" / "qnet_11_no_future_20261205" / "6051.html"
URL = "https://www.q-net.or.kr/crf005.do?gId=&gSite=Q&id=crf00503s02&jmCd=6051&jmInfoDivCcd=B0"
RAW_SHA256 = "9482655435a233d265e8b264c09e32c48203fd4fbaad7be55eae685cdee468b6"
SOURCE_ID = "qnet-item-6051-2026-round4-correction-20261205"
EVENT_ID = "qnet-legacy-2026:6051:1:practical_or_oral"
QUALIFICATION_ID = "NT:기능사:궤도장비정비기능사"
OLD_SOURCE_ID = "qnet-legacy-2026"
OLD_END = "2026-12-02"
CORRECT_END = "2026-12-05"


def verified_calendar() -> str:
    raw = RAW.read_bytes()
    if hashlib.sha256(raw).hexdigest() != RAW_SHA256:
        raise ValueError("Archived Q-Net page SHA-256 differs from the verified source")
    page = calendar_text(raw)
    if not page or "궤도장비정비기능사" not in raw.decode("utf-8", errors="replace"):
        raise ValueError("Archived page is not the item 6051 Q-Net calendar")
    expected = (
        r"2026년 정기 기능사 4회.*?"
        r"2026\.10\.12\s*~\s*2026\.10\.15.*?"
        r"2026\.11\.14\s*~\s*2026\.12\.05\s+2026\.12\.11"
    )
    if not re.search(expected, page):
        raise ValueError("Official round, registration, practical window or result changed")
    if "2027년" in page:
        raise ValueError("The page now contains a 2027 round; re-audit before use")
    return page


def event_row(connection: sqlite3.Connection) -> dict:
    connection.row_factory = sqlite3.Row
    row = connection.execute(
        "SELECT * FROM exam_event WHERE id=?", (EVENT_ID,)
    ).fetchone()
    if row is None:
        raise ValueError("Expected 2026 practical event is missing")
    return dict(row)


def verify_event(row: dict) -> None:
    required = {
        "qualification_id": QUALIFICATION_ID,
        "qualification_code": "6051",
        "exam_title": "2026년 정기 기능사 4회",
        "round_label": "2026년 정기 기능사 4회",
        "schedule_year": "2026",
        "phase": "practical_or_oral",
        "registration_start": "2026-10-12",
        "registration_end": "2026-10-15",
        "exam_start": "2026-11-14",
        "result_date": "2026-12-11",
    }
    for field, expected in required.items():
        if row[field] != expected:
            raise ValueError(f"Existing {field} differs from the same official 2026 round")
    if (row["source_id"], row["exam_end"]) not in {
        (OLD_SOURCE_ID, OLD_END), (SOURCE_ID, CORRECT_END)
    }:
        raise ValueError("Existing event has a different source or practical period")


def import_correction(connection: sqlite3.Connection) -> bool:
    calendar = verified_calendar()
    with connection:
        connection.execute("PRAGMA foreign_keys=ON")
        row = event_row(connection)
        verify_event(row)
        if row["source_id"] == SOURCE_ID:
            source = connection.execute(
                "SELECT sha256 FROM source_dataset WHERE id=?", (SOURCE_ID,)
            ).fetchone()
            if not source or source[0] != RAW_SHA256:
                raise ValueError("Existing correction source does not match archived HTML")
            return False
        connection.execute(
            "INSERT INTO source_dataset "
            "(id,title,provider,source_url,raw_path,retrieved_at_kst,source_modified_at,sha256,raw_row_count) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (
                SOURCE_ID,
                "Q-Net 궤도장비정비기능사 2026년 정기 기능사 4회 종목별 시험일정",
                "한국산업인력공단 Q-Net",
                URL,
                RAW.relative_to(ROOT).as_posix(),
                "2026-12-05T01:03:30+09:00",
                None,
                RAW_SHA256,
                1,
            ),
        )
        payload = {
            "qnet_code": "6051",
            "round": "2026년 정기 기능사 4회",
            "date_role": "practical_exam_window",
            "exam_start": "2026-11-14",
            "exam_end": CORRECT_END,
            "result_date": "2026-12-11",
            "individual_appointment_day_known": False,
            "source_schedule_text": calendar,
            "supersedes_source_id": row["source_id"],
            "supersedes_exam_end": row["exam_end"],
            "previous_raw_payload": json.loads(row["raw_payload_json"]),
        }
        connection.execute(
            "UPDATE exam_event SET source_id=?, source_row=1, source_record_id=?, "
            "source_record_url=?, exam_end=?, exam_date_raw=?, raw_payload_json=? "
            "WHERE id=?",
            (
                SOURCE_ID,
                "6051:2026-regular-function-4:practical",
                URL,
                CORRECT_END,
                "2026.11.14 ~ 2026.12.05",
                json.dumps(payload, ensure_ascii=False, sort_keys=True),
                EVENT_ID,
            ),
        )
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("Foreign key check failed")
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--import", dest="do_import", action="store_true")
    parser.add_argument("--db", type=Path, default=DATABASE)
    arguments = parser.parse_args()
    verified_calendar()
    with sqlite3.connect(arguments.db) as connection:
        row = event_row(connection)
        verify_event(row)
        changed = import_correction(connection) if arguments.do_import else False
    print(json.dumps({"event_id": EVENT_ID, "old_exam_end": row["exam_end"], "verified_exam_end": CORRECT_END, "date_role": "practical_exam_window_end", "database_written": changed}, ensure_ascii=False))


if __name__ == "__main__":
    main()
