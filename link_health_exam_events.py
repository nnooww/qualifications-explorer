"""Link saved health examination dates to exact national professional qualifications.

Dry run: python link_health_exam_events.py
Apply:   python link_health_exam_events.py --apply

The public health schedule contains examination names, not qualification codes.
Only an exact name match to one national professional qualification managed by
the issuing examination board is accepted. Variant names remain unlinked for
separate review. The source rows and their dates are never changed.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "catalog.sqlite3"
AUDIT_PATH = ROOT / "health_event_link_audit.json"
SOURCE_ID = "15061941"
PROVIDER = "한국보건의료인국가시험원"


def audit(connection: sqlite3.Connection) -> tuple[dict, list[tuple[str, str]]]:
    source = connection.execute(
        "SELECT id, title, provider, source_url, retrieved_at_kst, raw_row_count "
        "FROM source_dataset WHERE id=?", (SOURCE_ID,)
    ).fetchone()
    if source is None or source["provider"] != PROVIDER:
        raise ValueError("Official health examination source is missing or changed")

    candidates_by_name: dict[str, list[sqlite3.Row]] = defaultdict(list)
    for qualification in connection.execute(
        "SELECT id, name, managing_body FROM qualification "
        "WHERE family='national_professional'"
    ):
        candidates_by_name[qualification["name"]].append(qualification)

    events = connection.execute(
        "SELECT id, qualification_id, qualification_name, exam_start, "
        "exam_title FROM exam_event WHERE source_id=? ORDER BY source_row",
        (SOURCE_ID,),
    ).fetchall()
    if len(events) != source["raw_row_count"]:
        raise ValueError("Health examination event count disagrees with source record")

    links: list[tuple[str, str]] = []
    skipped: Counter[str] = Counter()
    skipped_names: dict[str, Counter[str]] = defaultdict(Counter)
    linked_names: Counter[str] = Counter()
    current_examples: list[dict] = []
    for event in events:
        name = event["qualification_name"]
        if event["qualification_id"]:
            skipped["already_linked"] += 1
            continue
        matches = candidates_by_name.get(name, [])
        if not matches:
            reason = "no_exact_national_professional_name"
        elif len(matches) != 1:
            reason = "ambiguous_national_professional_name"
        elif matches[0]["managing_body"] != PROVIDER:
            reason = "institution_mismatch"
        else:
            qualification = matches[0]
            links.append((qualification["id"], event["id"]))
            linked_names[name] += 1
            if (event["exam_start"] or "").startswith("2026-"):
                current_examples.append({
                    "qualification_name": name,
                    "qualification_id": qualification["id"],
                    "exam_start": event["exam_start"],
                    "exam_title": event["exam_title"],
                })
            continue
        skipped[reason] += 1
        skipped_names[reason][name] += 1

    report = {
        "source_id": SOURCE_ID,
        "source_provider": PROVIDER,
        "source_url": source["source_url"],
        "source_retrieved_at_kst": source["retrieved_at_kst"],
        "source_rows": len(events),
        "candidate_event_rows": len(links),
        "candidate_qualifications": len(linked_names),
        "candidate_rows_by_name": dict(sorted(linked_names.items())),
        "candidate_2026_examples": current_examples,
        "skipped_rows_by_reason": dict(sorted(skipped.items())),
        "skipped_names_by_reason": {
            reason: dict(sorted(counts.items()))
            for reason, counts in sorted(skipped_names.items())
        },
    }
    return report, links


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true",
                        help="Apply only the audited exact links to the existing database")
    args = parser.parse_args()
    if not DATABASE.exists():
        parser.error("catalog.sqlite3 is missing")

    connection = sqlite3.connect(DATABASE)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        report, links = audit(connection)
        if args.apply:
            with connection:
                for qualification_id, event_id in links:
                    cursor = connection.execute(
                        "UPDATE exam_event SET qualification_id=? "
                        "WHERE id=? AND source_id=? AND qualification_id IS NULL",
                        (qualification_id, event_id, SOURCE_ID),
                    )
                    if cursor.rowcount != 1:
                        raise ValueError(f"Health event changed before linking: {event_id}")
            report["applied_event_rows"] = len(links)
        else:
            report["applied_event_rows"] = 0
        AUDIT_PATH.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(json.dumps({
            "source_rows": report["source_rows"],
            "candidate_event_rows": report["candidate_event_rows"],
            "candidate_qualifications": report["candidate_qualifications"],
            "skipped_rows_by_reason": report["skipped_rows_by_reason"],
            "applied_event_rows": report["applied_event_rows"],
            "audit_path": str(AUDIT_PATH),
        }, ensure_ascii=False))
    finally:
        connection.close()


if __name__ == "__main__":
    main()
