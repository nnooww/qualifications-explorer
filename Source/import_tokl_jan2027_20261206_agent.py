"""Import two official ToKL Gangnam sittings in January 2027.

Default mode checks frozen official evidence and catalog read-only. Use --import
only after review to update the requested database.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sqlite3

from audit_tokl_jan2027_20261206_agent import (
    AUDIT, EXPECTED, ISSUER, QID, ROOT, SCHEDULE_URL, SOURCES,
    parse_schedule, verify_pqi, verify_receipt,
)
from build_exam_events import INSERT_EVENT, empty_event, upsert_source


SOURCE_ID = "tokl-official-jan2027-sittings-20261206-agent"


def checked_audit() -> dict:
    audit = json.loads(AUDIT.read_text(encoding="utf-8"))
    if (audit["qualification_id"], audit["issuer"],
            audit["registration_number"], audit["events"]) != (
            QID, ISSUER, QID[2:], EXPECTED):
        raise ValueError("ToKL audit identity or dates changed")
    bodies = {}
    for kind, (relative_path, url) in SOURCES.items():
        evidence = audit["sources"][kind]
        body = (ROOT / relative_path).read_bytes()
        if (evidence["raw_path"] != relative_path or evidence["url"] != url
                or evidence["bytes"] != len(body)
                or evidence["sha256"] != hashlib.sha256(body).hexdigest()):
            raise ValueError(f"Frozen official ToKL source changed: {kind}")
        bodies[kind] = body
    if parse_schedule(bodies["issuer_schedule"]) != EXPECTED:
        raise ValueError("ToKL schedule no longer matches audit")
    verify_receipt(bodies["issuer_receipt"], EXPECTED)
    verify_pqi(bodies["pqi_registration"])
    return audit


def make_events(audit: dict) -> list[dict]:
    events = []
    for index, row in enumerate(audit["events"], 1):
        date = row["exam_start"]
        event = empty_event(
            f"{SOURCE_ID}:{index}", SOURCE_ID, index,
            "국어능력인증시험",
            {"official_row": row, "registration_number": QID[2:]},
        )
        event.update(
            source_record_id=f"{QID[2:]}:{date}:gangnam",
            source_record_url=SCHEDULE_URL,
            qualification_id=QID,
            qualification_type="등록민간자격",
            exam_title=f"2027년 국어능력인증시험 {row['round_label']}",
            exam_kind="상설시험",
            round_label=row["round_label"],
            phase="unspecified",
            phase_raw="시험",
            schedule_year="2027",
            schedule_year_basis="official_issuer_schedule_page",
            registration_start=row["registration_start"],
            registration_end=row["registration_end"],
            exam_date_raw=date,
            exam_start=date,
            exam_end=date,
            exam_start_time=row["exam_start_time"],
            exam_location="강남센터",
            result_date=row["result_date"],
        )
        events.append(event)
    return events


def verify_catalog(connection: sqlite3.Connection, events: list[dict]) -> None:
    identity = connection.execute(
        "SELECT name,managing_body,status,registration_number,accredited,"
        "grade_accredited FROM qualification WHERE id=?", (QID,),
    ).fetchone()
    if identity != (
            "국어능력인증시험", ISSUER, "등록완료", QID[2:], "등록", "N"):
        raise ValueError(f"ToKL catalog identity changed: {identity}")
    for event in events:
        other = connection.execute(
            "SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=? "
            "AND source_id<>? LIMIT 1",
            (QID, event["exam_start"], SOURCE_ID),
        ).fetchone()
        if other:
            raise ValueError(f"ToKL sitting already saved from another source: {other[0]}")


def import_events(connection: sqlite3.Connection, audit: dict,
                  events: list[dict]) -> None:
    verify_catalog(connection, events)
    connection.execute("PRAGMA foreign_keys=ON")
    schedule = audit["sources"]["issuer_schedule"]
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "국어능력인증시험 2027년 1월 강남센터 공식 일정",
            "provider": ISSUER,
            "source_url": SCHEDULE_URL,
            "raw_path": schedule["raw_path"],
            "retrieved_at_kst": audit["checked_at_kst"],
            "source_modified_at": None,
            "sha256": schedule["sha256"],
            "rows": len(events),
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        for event in events:
            connection.execute(INSERT_EVENT, event)
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("ToKL import violates catalog foreign keys")
    count = connection.execute(
        "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,),
    ).fetchone()[0]
    if count != 2:
        raise ValueError(f"Expected two ToKL sittings, got {count}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    audit = checked_audit()
    events = make_events(audit)
    if args.do_import:
        with sqlite3.connect(args.database, timeout=30) as connection:
            import_events(connection, audit, events)
    else:
        with sqlite3.connect(f"file:{args.database.resolve()}?mode=ro",
                             uri=True) as connection:
            verify_catalog(connection, events)
    print(json.dumps({
        "imported": args.do_import,
        "qualification_id": QID,
        "exam_dates": [event["exam_start"] for event in events],
        "registration_end": events[0]["registration_end"],
        "result_date": events[0]["result_date"],
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
