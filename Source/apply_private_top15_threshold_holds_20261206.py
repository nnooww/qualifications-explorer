"""Hold four future private schedules pending distinct-acquirer evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parent
AUDIT = ROOT / "audit_private_saved_event_threshold_top15_20261206_private_next_batch.json"
REPORT = ROOT / "audit_private_top15_threshold_holds_applied_20261206.json"
EXPECTED = {
    "P:2023-004792": 2,  # TPAC
    "P:2025-006210": 5,  # AIBT
    "P:2013-2419": 1,  # 금융투자분석사
    "P:2010-0438": 1,  # 원산지관리사
}
KST = timezone(timedelta(hours=9))


def inspect(connection: sqlite3.Connection) -> dict[str, list[dict]]:
    audit = json.loads(AUDIT.read_text(encoding="utf-8"))
    entries = {entry["qualification_id"]: entry for entry in audit["entries"]}
    if not set(EXPECTED) <= set(entries):
        raise ValueError("Required qualification audit is incomplete")
    connection.row_factory = sqlite3.Row
    found = {}
    for qid, count in EXPECTED.items():
        entry = entries[qid]
        pqi = entry["pqi"]
        if (entry["decision"] != "hold_pending_official_distinct_cumulative_count"
                or pqi["one_grade_year_over_1000"]
                or not all(pqi[key] for key in (
                    "registered_number_verified", "issuer_verified", "current_grade_tokens_verified"))):
            raise ValueError(f"Acquisition threshold or identity changed for {qid}")
        if hashlib.sha256((ROOT / pqi["raw_path"]).read_bytes()).hexdigest() != pqi["raw_sha256"]:
            raise ValueError(f"PQI snapshot changed for {qid}")
        qualification = connection.execute(
            "SELECT name,grade,managing_body,family,status FROM qualification WHERE id=?", (qid,)
        ).fetchone()
        if (not qualification or (qualification["name"], qualification["grade"],
                qualification["managing_body"]) !=
                (entry["name"], entry["grade"], entry["issuer"])
                or qualification["family"] != "private" or qualification["status"] != "등록완료"):
            raise ValueError(f"Qualification changed for {qid}")
        rows = [dict(row) for row in connection.execute(
            "SELECT id,source_id,exam_start FROM exam_event WHERE qualification_id=? ORDER BY id", (qid,)
        )]
        audited = {(event["id"], event["source_id"], event["exam_start"])
                   for event in entry["saved_future_events"]}
        actual = {(row["id"], row["source_id"], row["exam_start"]) for row in rows}
        if len(rows) != count or entry["saved_future_event_count"] != count or actual != audited:
            raise ValueError(f"Saved event set no longer matches audit for {qid}")
        evidence = connection.execute(
            "SELECT verdict FROM qualification_acquisition_evidence WHERE qualification_id=?", (qid,)
        ).fetchone()
        if evidence and evidence["verdict"] == "over_1000_verified":
            raise ValueError(f"Verified acquisition proof now exists for {qid}")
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
