"""Read-only full Q-Net gap audit and bounded official 2026/2027 API recheck.

The 2027 heritage craft multi-day windows are not individual exam days.
Other professional preannouncements with a single stated exam day remain in scope.
Only mapped, visible Q-Net qualifications are included. No database writes.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "web"))
from live_schedule import LIVE_SCHEDULES, SOURCE_URL  # noqa: E402
from search_index import visible_qualification_sql  # noqa: E402

DB = ROOT / "catalog.sqlite3"
AUDIT = ROOT / "audit_qnet_future_gaps_20261206_child.json"
TODAY = "2026-12-06"


def mapped_visible(connection: sqlite3.Connection) -> list[dict]:
    connection.row_factory = sqlite3.Row
    visible = visible_qualification_sql(connection)
    sql = f"""
        WITH first_event AS (
            SELECT e.*, ROW_NUMBER() OVER (
                PARTITION BY e.qualification_id ORDER BY e.exam_start,e.id
            ) rn
            FROM exam_event e
            WHERE e.exam_start>=?
              AND COALESCE(e.schedule_year_basis,'')<>'official_preannouncement_window'
        )
        SELECT m.qnet_code,m.qnet_qualgbcd,m.grade_check,m.match_method,
               q.id AS qualification_id,q.family,q.name,q.grade,q.status,
               e.id AS event_id,e.source_id AS event_source_id,
               e.schedule_year_basis,e.exam_start,e.exam_end,e.phase,
               e.registration_start,e.registration_end,e.result_date
        FROM qnet_catalog_map m
        JOIN qualification q ON q.id=m.qualification_id
        LEFT JOIN first_event e ON e.qualification_id=q.id AND e.rn=1
        WHERE {visible}
        ORDER BY q.family,q.name,m.qnet_code
    """
    rows = [dict(x) for x in connection.execute(sql, (TODAY,))]
    if len(rows) != len({x["qualification_id"] for x in rows}):
        raise ValueError("A visible Q-Net qualification has multiple code mappings")
    for row in rows:
        if row["qnet_qualgbcd"] not in {"T", "S"}:
            raise ValueError(f"Unexpected Q-Net family: {row['qualification_id']}")
        if row["family"] not in {"national_technical", "national_professional"}:
            raise ValueError(f"Unexpected qualification family: {row['qualification_id']}")
    return rows


def lookup_one(row: dict) -> dict:
    result = LIVE_SCHEDULES.lookup(row["qnet_code"], row["qnet_qualgbcd"], (2026, 2027))
    return {
        "qualification_id": row["qualification_id"],
        "name": row["name"],
        "qnet_code": row["qnet_code"],
        "qnet_kind": row["qnet_qualgbcd"],
        "grade_check": row["grade_check"],
        "api_status": result.status,
        "checked_at_kst": result.checked_at_kst,
        "api_events": [x for x in result.events if (x.get("exam_end") or x.get("exam_start") or "") >= TODAY],
        "reason": result.reason,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DB)
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--reuse-api", action="store_true",
                        help="Reuse this audit's earlier same-day API checks while refreshing local analysis")
    args = parser.parse_args()
    if not 1 <= args.workers <= 5:
        raise ValueError("workers must be 1..5 to protect the official API")
    with sqlite3.connect(f"file:{args.database.as_posix()}?mode=ro", uri=True) as connection:
        rows = mapped_visible(connection)
        windows = {}
        for r in rows:
            windows[r["qualification_id"]] = connection.execute(
                "SELECT COUNT(*) FROM exam_event WHERE qualification_id=? AND exam_start>=? "
                "AND schedule_year_basis='official_preannouncement_window'",
                (r["qualification_id"], TODAY),
            ).fetchone()[0]
    no_exact = [r for r in rows if r["event_id"] is None]
    missing_fields = [r for r in rows if r["event_id"] is not None
                      and any(r[f] is None for f in ("registration_start", "registration_end", "result_date"))]
    first_future = [r for r in rows if r["event_id"] is not None]
    invalid_order = [r["qualification_id"] for r in first_future
                     if (r["registration_end"] and r["exam_start"]
                         and r["registration_end"] >= r["exam_start"])
                     or (r["result_date"] and r["exam_start"]
                         and r["result_date"] < (r["exam_end"] or r["exam_start"]))
                     or (r["registration_start"] and r["registration_end"]
                         and r["registration_start"] > r["registration_end"])]
    technical_notes = json.loads((ROOT / "non_qnet_schedule_sources.json").read_text(encoding="utf-8"))["by_qualification"]
    professional_notes = json.loads((ROOT / "qnet_professional_display_notes_20261125.json").read_text(encoding="utf-8"))["by_qualification"]
    if not LIVE_SCHEDULES.key and not args.reuse_api:
        raise RuntimeError("DATA_GO_KR_SERVICE_KEY is not configured")
    checked = []
    if args.reuse_api:
        previous = json.loads(AUDIT.read_text(encoding="utf-8"))
        checked = previous.get("no_future_non_window_api_checks")
        if checked is None:
            checked = previous["no_future_non_preannouncement_api_checks"]
        if {x["qualification_id"] for x in checked} != {x["qualification_id"] for x in no_exact}:
            raise ValueError("Saved API audit targets differ from today's mapped qualifications")
    else:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            jobs = {pool.submit(lookup_one, r): r for r in no_exact}
            for future in as_completed(jobs):
                record = future.result()
                checked.append(record)
                print(f"{len(checked):2}/{len(no_exact)} {record['qualification_id']} "
                      f"{record['api_status']} {len(record['api_events'])}", flush=True)
    for record in checked:
        record["preliminary_window_count"] = windows[record["qualification_id"]]
        record["preliminary_window_only"] = bool(record["preliminary_window_count"])
        note = technical_notes.get(record["qualification_id"]) or professional_notes.get(record["qualification_id"])
        record["saved_official_explanation"] = {
            "status_label": note.get("status_label"), "url": note.get("url"),
            "note": note.get("note"),
        } if note else None
    checked.sort(key=lambda x: (x["qnet_kind"], x["name"], x["qnet_code"]))
    audit = {
        "checked_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "database_written": False,
        "official_api_source": SOURCE_URL,
        "api_years": [2026, 2027],
        "visible_mapped_count": len(rows),
        "visible_mapped_by_family": {
            family: sum(r["family"] == family for r in rows)
            for family in ("national_technical", "national_professional")
        },
        "first_future_non_window_count": len(rows) - len(no_exact),
        "first_future_source_counts": dict(sorted(Counter(r["event_source_id"] for r in first_future).items())),
        "first_future_invalid_date_order": invalid_order,
        "first_future_event_missing_registration_or_result_count": len(missing_fields),
        "first_future_event_missing_registration_or_result": missing_fields,
        "no_future_non_window_count": len(no_exact),
        "no_future_non_window_api_checks": checked,
        "interpretation": "Q-Net 2027 heritage craft multi-day preannouncement periods are not individual appointment dates. Other professional preannouncements with a single stated exam day are included. An empty API response does not rule out a separate official notice.",
    }
    AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"visible_mapped": len(rows), "no_exact": len(no_exact),
                      "first_missing": len(missing_fields),
                      "api_future_records": sum(len(x["api_events"]) for x in checked),
                      "api_failures": sum(x["api_status"] != "live" for x in checked)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
