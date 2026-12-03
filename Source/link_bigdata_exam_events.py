"""Link the public data-certification schedule to 빅데이터분석기사.

The 15062838 source calls the same national technical qualification
`빅데이터분석기사-필기` and `빅데이터분석기사-실기`. The current catalog stores the
legal qualification as `빅데이터분석기사`. Only those two exact source labels are
eligible. Other data-certification and healthcare rows stay untouched.

Run `python link_bigdata_exam_events.py` to write an audit without changing the
database. Run `python link_bigdata_exam_events.py --apply` after reviewing it.
Repeated application is safe: it only fills NULL qualification_id values.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
AUDIT = ROOT / "audit_bigdata_exam_links.json"
SOURCE_ID = "15062838"
QUALIFICATION_NAME = "빅데이터분석기사"
PHASE_BY_LABEL = {
    "빅데이터분석기사-필기": "written",
    "빅데이터분석기사-실기": "practical",
}
KST = timezone(timedelta(hours=9))


def prepare(connection: sqlite3.Connection) -> tuple[str, list[sqlite3.Row], dict]:
    matches = connection.execute(
        "SELECT id, name, family, grade FROM qualification "
        "WHERE name=? AND family='national_technical'",
        (QUALIFICATION_NAME,),
    ).fetchall()
    if len(matches) != 1 or matches[0]["grade"] != "기사":
        raise ValueError("Expected one current national technical 기사 qualification")
    target_id = matches[0]["id"]

    placeholders = ",".join("?" for _ in PHASE_BY_LABEL)
    events = connection.execute(
        "SELECT id, qualification_name, phase, exam_start, exam_end, "
        "qualification_id, source_row FROM exam_event "
        f"WHERE source_id=? AND qualification_name IN ({placeholders}) "
        "ORDER BY exam_start, source_row",
        (SOURCE_ID, *PHASE_BY_LABEL),
    ).fetchall()
    if not events:
        raise ValueError("Expected public data-certification rows were not imported")
    for event in events:
        if event["phase"] != PHASE_BY_LABEL[event["qualification_name"]]:
            raise ValueError(f"Source label/phase conflict in {event['id']}")
        if event["qualification_id"] not in (None, target_id):
            raise ValueError(f"Conflicting qualification link in {event['id']}")

    today = datetime.now(KST).date().isoformat()
    pending = [event for event in events if event["qualification_id"] is None]
    audit = {
        "source_id": SOURCE_ID,
        "source_url": "https://www.data.go.kr/data/15062838/fileData.do",
        "qualification_id": target_id,
        "qualification_name": QUALIFICATION_NAME,
        "exact_labels": PHASE_BY_LABEL,
        "source_event_count": len(events),
        "pending_link_count": len(pending),
        "already_linked_count": len(events) - len(pending),
        "future_events": [
            {"id": event["id"], "phase": event["phase"],
             "exam_start": event["exam_start"], "exam_end": event["exam_end"]}
            for event in events if (event["exam_end"] or event["exam_start"] or "") >= today
        ],
        "source_rows": [event["source_row"] for event in events],
    }
    return target_id, pending, audit


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Fill the audited NULL links")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    args = parser.parse_args()

    connection = sqlite3.connect(DB)
    connection.row_factory = sqlite3.Row
    try:
        target_id, pending, audit = prepare(connection)
        args.audit_output.write_text(
            json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        if args.apply:
            with connection:
                for event in pending:
                    changed = connection.execute(
                        "UPDATE exam_event SET qualification_id=? "
                        "WHERE id=? AND qualification_id IS NULL",
                        (target_id, event["id"]),
                    ).rowcount
                    if changed != 1:
                        raise RuntimeError(f"Link changed concurrently: {event['id']}")
        print(json.dumps({
            "audit": str(args.audit_output),
            "source_events": audit["source_event_count"],
            "pending_links": audit["pending_link_count"],
            "future_events": audit["future_events"],
            "applied": args.apply,
        }, ensure_ascii=False))
    finally:
        connection.close()


if __name__ == "__main__":
    main()
