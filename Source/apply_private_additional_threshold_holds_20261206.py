"""Hold GTQ-AI and 원산지실무사 dates until the user threshold is proven."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parent
AUDIT = ROOT / "audit_gtq_ai_origin_practitioner_threshold_20261206_agent.json"
REPORT = ROOT / "audit_private_additional_threshold_holds_applied_20261206.json"
EXPECTED = {"P:2025-007004": 7, "P:2015-004250": 1}
KST = timezone(timedelta(hours=9))


def inspect(connection: sqlite3.Connection) -> dict[str, list[dict]]:
    audit = json.loads(AUDIT.read_text(encoding="utf-8"))
    entries = {entry["qualification_id"]: entry for entry in audit["entries"]}
    if set(entries) != set(EXPECTED):
        raise ValueError("Unexpected audit qualification set")
    connection.row_factory = sqlite3.Row
    found = {}
    for qid, count in EXPECTED.items():
        entry = entries[qid]
        if (entry["decision"] != "hold_candidate_pending_official_distinct_holder_evidence"
                or entry["one_grade_year_over_1000"]
                or entry["official_cumulative_distinct_count_in_reviewed_source"]):
            raise ValueError(f"Threshold status changed for {qid}")
        raw = ROOT / entry["pqi_raw_path"]
        if hashlib.sha256(raw.read_bytes()).hexdigest() != entry["pqi_raw_sha256"]:
            raise ValueError(f"PQI snapshot changed for {qid}")
        qualification = connection.execute(
            "SELECT name,managing_body,family,status FROM qualification WHERE id=?", (qid,)
        ).fetchone()
        if (not qualification or (qualification["name"], qualification["managing_body"])
                != (entry["name"], entry["issuer"]) or qualification["family"] != "private"
                or qualification["status"] != "등록완료"):
            raise ValueError(f"Qualification changed for {qid}")
        rows = [dict(row) for row in connection.execute(
            "SELECT id,source_id,exam_start FROM exam_event WHERE qualification_id=? ORDER BY id", (qid,)
        )]
        actual = {(row["id"], row["source_id"], row["exam_start"]) for row in rows}
        audited = {(row["id"], row["source_id"], row["exam_start"])
                   for row in entry["saved_future_events"]}
        if len(rows) != count or entry["saved_future_event_count"] != count or actual != audited:
            raise ValueError(f"Event audit changed for {qid}")
        proof = connection.execute(
            "SELECT verdict FROM qualification_acquisition_evidence WHERE qualification_id=?", (qid,)
        ).fetchone()
        if proof and proof["verdict"] == "over_1000_verified":
            raise ValueError(f"Official cumulative proof is now saved for {qid}")
        found[qid] = rows
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    with sqlite3.connect(args.database, timeout=30) as connection:
        rows = inspect(connection)
        if args.apply:
            connection.execute("PRAGMA foreign_keys=ON")
            with connection:
                for qid in EXPECTED:
                    connection.execute("DELETE FROM exam_event WHERE qualification_id=?", (qid,))
                if connection.execute("PRAGMA foreign_key_check").fetchone():
                    raise ValueError("Foreign key check failed")
    report = {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "source_audit": AUDIT.name,
        "held_event_count": sum(map(len, rows.values())),
        "held_events": rows,
        "qualifications_retained": True,
        "applied": args.apply,
    }
    if args.apply:
        REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"applied": args.apply, "held_events": report["held_event_count"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
