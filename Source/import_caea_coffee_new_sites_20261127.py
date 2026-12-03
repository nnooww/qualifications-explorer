"""Import six newly published coffee-barista grade 2 practical venues.

The 2026-11-25 snapshot remains the source for its original sessions. This
append-only source preserves their IDs when the live table inserts new rows.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from collections import Counter
from datetime import datetime
from pathlib import Path

from build_exam_events import INSERT_EVENT, upsert_source
from import_caea_coffee_2026_2027 import (
    KST,
    ROOT,
    SOURCES,
    cells,
    parse_local_site,
    verified_page,
    verify_identity,
)


SOURCE_ID = "caea-coffee-grade2-new-sites-20261127"
NEW_PATH = "raw/recheck_20261127_coffee_grade2_practical.html"
NEW_SHA256 = "df82d1fd8e00454f7ab61f9cc9afbdf198b7d07781a40c5813ca39067651be78"
AUDIT_PATH = ROOT / "audit_caea_coffee_new_sites_20261127.json"


def new_events() -> list[dict]:
    old_spec = SOURCES[(2, "practical")]
    new_spec = {**old_spec, "id": SOURCE_ID, "path": NEW_PATH, "sha256": NEW_SHA256}
    old_rows = [row for row in cells(verified_page(old_spec)) if row[0].isdigit()]
    new_rows = [row for row in cells(verified_page(new_spec)) if row[0].isdigit()]
    original = Counter(tuple(row[1:]) for row in old_rows)
    current = Counter(tuple(row[1:]) for row in new_rows)
    if original - current:
        raise ValueError("A previously published practical row disappeared or changed")
    additions = current - original
    if sum(additions.values()) != 6 or len(old_rows) != 25 or len(new_rows) != 31:
        raise ValueError("Expected the six verified new grade 2 rows")
    parsed, warnings = parse_local_site(new_spec, 2)
    if warnings:
        raise ValueError(f"Unexpected current grade 2 row warning: {warnings}")
    events = []
    remaining = additions.copy()
    for event in parsed:
        row = json.loads(event["raw_payload_json"])["official_row"]
        key = tuple(row[1:])
        if remaining[key] > 0:
            remaining[key] -= 1
            events.append(event)
    if len(events) != 6 or any(remaining.values()):
        raise ValueError("Six new rows did not parse into six future exam events")
    if any(event["phase"] != "practical" or event["exam_start"] < "2026-11-27"
           for event in events):
        raise ValueError("Unexpected grade 2 phase or past date")
    if len({event["id"] for event in events}) != 6:
        raise ValueError("Duplicate grade 2 event ID")
    return events


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    events = new_events()
    with sqlite3.connect(args.database, timeout=30) as connection:
        verify_identity(connection)
        existing = {
            (row[0], row[1], row[2])
            for row in connection.execute(
                "SELECT exam_start,exam_location,phase FROM exam_event "
                "WHERE qualification_id=? AND source_id<>?",
                ("P:2008-0125", SOURCE_ID),
            )
        }
        if any((event["exam_start"], event["exam_location"], event["phase"]) in existing
               for event in events):
            raise ValueError("New practical venue duplicates an existing qualification event")
        if args.do_import:
            connection.execute("PRAGMA foreign_keys=ON")
            with connection:
                upsert_source(connection, {
                    "id": SOURCE_ID,
                    "title": "커피바리스타 2급 2026년 11월 27일 신규 실기 시험장",
                    "provider": "(사)한국커피바리스타협회",
                    "source_url": SOURCES[(2, "practical")]["url"],
                    "raw_path": NEW_PATH,
                    "retrieved_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
                    "source_modified_at": None,
                    "sha256": NEW_SHA256,
                    "rows": 6,
                })
                connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
                connection.executemany(INSERT_EVENT, events)
            actual = connection.execute(
                "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,)
            ).fetchone()[0]
            if actual != 6:
                raise ValueError(f"Expected six saved grade 2 events, found {actual}")
    AUDIT_PATH.write_text(json.dumps({
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "imported": args.do_import,
        "source_url": SOURCES[(2, "practical")]["url"],
        "snapshot": NEW_PATH,
        "sha256": NEW_SHA256,
        "basis": "Six rows present on 2026-11-27 but absent from the pinned 2026-11-25 official table; original rows retained",
        "events": [{
            "id": event["id"],
            "exam_start": event["exam_start"],
            "result_date": event["result_date"],
            "exam_location": event["exam_location"],
            "official_row": json.loads(event["raw_payload_json"])["official_row"],
        } for event in events],
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events)}))


if __name__ == "__main__":
    main()
