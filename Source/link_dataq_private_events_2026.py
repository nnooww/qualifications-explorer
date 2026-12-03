"""Link exact 2026 DataQ exam rows to their registered private qualifications.

The official CSV uses grade-level exam names while the registration catalog
stores one record per qualification family. This script verifies the official
source, registration numbers, names, issuer, and every phase before linking.
It never generates dates. Run without --apply for an audit only.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
AUDIT = ROOT / "audit_dataq_private_links_2026.json"
SOURCE_ID = "15062838"
SOURCE_URL = "https://www.data.go.kr/data/15062838/fileData.do"
ISSUER = "재단법인 한국데이터산업진흥원"
KST = timezone(timedelta(hours=9))
TARGETS = {
    "2011-0771": "SQL",
    "2014-1112": "데이터분석",
    "2008-0307": "데이터아키텍처",
}
EXAMS = {
    "SQL 개발자(SQLD)": ("2011-0771", "written"),
    "SQL 전문가(SQLP)": ("2011-0771", "written"),
    "데이터분석 준전문가(ADsP)": ("2014-1112", "written"),
    "데이터분석 전문가(ADP)-필기": ("2014-1112", "written"),
    "데이터 분석 전문가(ADP)-실기": ("2014-1112", "practical"),
    "데이터아키텍처 전문가(DAP)": ("2008-0307", "written"),
    "데이터아키텍처 준전문가(DAsP)": ("2008-0307", "written"),
}


def resolve_targets(connection: sqlite3.Connection) -> dict[str, str]:
    resolved = {}
    for registration, name in TARGETS.items():
        rows = connection.execute(
            "SELECT id, name, family, registration_number, managing_body, status "
            "FROM qualification WHERE registration_number=?", (registration,)
        ).fetchall()
        if len(rows) != 1:
            raise ValueError(f"Expected one private qualification for {registration}")
        row = rows[0]
        if (row["id"] != f"P:{registration}" or row["name"] != name
                or row["family"] != "private" or row["managing_body"] != ISSUER
                or row["status"] != "등록완료"):
            raise ValueError(f"Registration, name, issuer, or status conflict for {registration}")
        resolved[registration] = row["id"]
    return resolved


def prepare(connection: sqlite3.Connection) -> tuple[list[tuple[str, str]], dict]:
    source = connection.execute(
        "SELECT provider, source_url FROM source_dataset WHERE id=?", (SOURCE_ID,)
    ).fetchone()
    if not source or source["provider"] != "한국데이터산업진흥원" or source["source_url"] != SOURCE_URL:
        raise ValueError("The stored DataQ source is not the expected official CSV")
    target_ids = resolve_targets(connection)
    placeholders = ",".join("?" for _ in EXAMS)
    events = connection.execute(
        "SELECT id, qualification_name, phase, qualification_id, source_row, "
        "exam_start, exam_end FROM exam_event "
        f"WHERE source_id=? AND schedule_year='2026' AND qualification_name IN ({placeholders}) "
        "ORDER BY qualification_name, source_row",
        (SOURCE_ID, *EXAMS),
    ).fetchall()
    if not events or {event["qualification_name"] for event in events} != set(EXAMS):
        raise ValueError("The seven exact DataQ exam labels are not all present")

    pending: list[tuple[str, str]] = []
    for event in events:
        registration, phase = EXAMS[event["qualification_name"]]
        target_id = target_ids[registration]
        if event["phase"] != phase or not event["exam_start"]:
            raise ValueError(f"Phase or exam date conflict in {event['id']}")
        if event["qualification_id"] not in (None, target_id):
            raise ValueError(f"Conflicting qualification link in {event['id']}")
        if event["qualification_id"] is None:
            pending.append((target_id, event["id"]))

    today = datetime.now(KST).date().isoformat()
    audit = {
        "source_id": SOURCE_ID,
        "source_url": SOURCE_URL,
        "schedule_year": "2026",
        "registration_to_qualification_id": target_ids,
        "exact_exam_labels": {name: {"registration_number": registration, "phase": phase}
                              for name, (registration, phase) in EXAMS.items()},
        "source_event_count": len(events),
        "pending_link_count": len(pending),
        "already_linked_count": len(events) - len(pending),
        "future_events": [
            {"id": event["id"], "exam_start": event["exam_start"]}
            for event in events if (event["exam_end"] or event["exam_start"]) >= today
        ],
    }
    return pending, audit


def apply(connection: sqlite3.Connection, pending: list[tuple[str, str]]) -> int:
    with connection:
        for target_id, event_id in pending:
            changed = connection.execute(
                "UPDATE exam_event SET qualification_id=? "
                "WHERE id=? AND qualification_id IS NULL",
                (target_id, event_id),
            ).rowcount
            if changed != 1:
                raise RuntimeError(f"Link changed concurrently: {event_id}")
    return len(pending)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Write audited qualification links")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    args = parser.parse_args()

    with closing(sqlite3.connect(DB)) as connection:
        connection.row_factory = sqlite3.Row
        pending, audit = prepare(connection)
        args.audit_output.write_text(
            json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        applied = apply(connection, pending) if args.apply else 0
    print(json.dumps({"source_events": audit["source_event_count"],
                      "pending_links": audit["pending_link_count"],
                      "applied": applied}, ensure_ascii=False))


if __name__ == "__main__":
    main()
