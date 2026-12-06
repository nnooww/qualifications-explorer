"""Hold six private schedules whose >1,000 distinct-acquirer proof is absent.

The qualifications stay searchable. This removes only their saved exam rows
until a registration-specific official cumulative count is established.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parent
AUDIT = ROOT / "audit_private_existing_threshold_20261206_agent.json"
REPORT = ROOT / "audit_private_threshold_holds_applied_20261206.json"
KST = timezone(timedelta(hours=9))
EXPECTED = {
    "P:2010-0402": (6, "kmaa-2027-broadcast-stage-plan"),
    "P:2009-0203": (2, "aiot-2026-dec13-official"),
    "P:2011-0713": (2, "kie-privacy-2026-2027"),
    "P:2008-0202": (11, "kkf-test-apply-t3-20261203"),
    "P:2008-0203": (5, "kkf-test-apply-t2-20261203"),
    "P:2017-004402": (1, "kkf-test-apply-t4-20261203"),
}
KKF_IDS = {"P:2008-0202", "P:2008-0203", "P:2017-004402"}


def verify_audit() -> dict[str, dict]:
    payload = json.loads(AUDIT.read_text(encoding="utf-8"))
    entries = {row["qualification_id"]: row for row in payload["entries"]
               if row["decision"] == "hold_pending_official_cumulative_distinct_count"}
    if set(entries) != set(EXPECTED):
        raise ValueError("Held qualification set changed")
    for qid, entry in entries.items():
        if entry["single_grade_year_over_1000"] or entry["official_cumulative_distinct_count_in_reviewed_sources"]:
            raise ValueError(f"Threshold has been proven for {qid}; do not hold")
        raw = ROOT / entry["raw_path"]
        if hashlib.sha256(raw.read_bytes()).hexdigest() != entry["raw_sha256"]:
            raise ValueError(f"PQI snapshot changed for {qid}")
        if entry["future_saved_event_count"] != len(entry["future_saved_events"]):
            raise ValueError(f"Incomplete event audit for {qid}")
    return entries


def inspect(connection: sqlite3.Connection, entries: dict[str, dict]) -> dict[str, list[dict]]:
    connection.row_factory = sqlite3.Row
    found: dict[str, list[dict]] = {}
    for qid, (count, source) in EXPECTED.items():
        qualification = connection.execute(
            "SELECT name,family,status FROM qualification WHERE id=?", (qid,)
        ).fetchone()
        if (not qualification or qualification["name"] != entries[qid]["qualification_name"]
                or qualification["family"] != "private" or qualification["status"] != "등록완료"):
            raise ValueError(f"Qualification identity changed for {qid}")
        rows = [dict(row) for row in connection.execute(
            "SELECT id,source_id,exam_start FROM exam_event WHERE qualification_id=? ORDER BY id", (qid,)
        )]
        if len(rows) != count or any(row["source_id"] != source for row in rows):
            raise ValueError(f"Event set changed for {qid}: {len(rows)}")
        saved_future = {row["id"] for row in rows if row["exam_start"] >= "2026-12-06"}
        audited_future = {row["event_id"] for row in entries[qid]["future_saved_events"]}
        if saved_future != audited_future:
            raise ValueError(f"Future event audit no longer matches {qid}")
        found[qid] = rows
    for qid in KKF_IDS:
        evidence = connection.execute(
            "SELECT verdict,source_id,lower_bound_count,breakdown_json "
            "FROM qualification_acquisition_evidence WHERE qualification_id=?", (qid,)
        ).fetchone()
        if (not evidence or evidence["verdict"] != "over_1000_verified"
                or evidence["source_id"] != "kkf-official-acquisitions-2024-2025-20261203"
                or evidence["lower_bound_count"] <= 1000):
            raise ValueError(f"KKF evidence changed for {qid}")
        breakdown = json.loads(evidence["breakdown_json"])
        if "Sum only issuer-published 2024 and 2025" not in breakdown.get("method", ""):
            raise ValueError(f"KKF evidence was already corrected for {qid}")
    return found


def apply(connection: sqlite3.Connection, found: dict[str, list[dict]]) -> None:
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        for qid in EXPECTED:
            connection.execute("DELETE FROM exam_event WHERE qualification_id=?", (qid,))
        for qid in KKF_IDS:
            row = connection.execute(
                "SELECT breakdown_json FROM qualification_acquisition_evidence WHERE qualification_id=?", (qid,)
            ).fetchone()
            breakdown = json.loads(row[0])
            breakdown["method"] = (
                "Issuer-published annual acquisition counts are retained for context; "
                "adding years or grades does not prove distinct cumulative acquirers."
            )
            breakdown["cumulative_distinct_count_verified"] = False
            connection.execute(
                "UPDATE qualification_acquisition_evidence SET lower_bound_count=0, "
                "verdict='current_total_unknown', breakdown_json=? WHERE qualification_id=?",
                (json.dumps(breakdown, ensure_ascii=False), qid),
            )
        for qid in EXPECTED:
            if connection.execute("SELECT 1 FROM exam_event WHERE qualification_id=? LIMIT 1", (qid,)).fetchone():
                raise ValueError(f"Held events remain for {qid}")
        if connection.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("Foreign key check failed")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    entries = verify_audit()
    with sqlite3.connect(args.database, timeout=30) as connection:
        found = inspect(connection, entries)
        if args.apply:
            apply(connection, found)
    report = {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "source_audit": AUDIT.name,
        "qualification_ids": list(EXPECTED),
        "held_exam_events": found,
        "held_event_count": sum(map(len, found.values())),
        "corrected_kkf_acquisition_evidence": sorted(KKF_IDS),
        "qualifications_retained": True,
        "applied": args.apply,
    }
    if args.apply:
        REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"applied": args.apply, "held_exam_events": report["held_event_count"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
