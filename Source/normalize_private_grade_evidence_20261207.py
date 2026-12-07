"""Record proven private-qualification acquisition lower bounds from PQI.

One official grade/year count above 1,000 is a conservative lower bound for
the qualification. It is not a sum of grades or years and is not an exact
lifetime distinct-holder count. The source rows and compressed HTML snapshots
were collected on 2026-11-25.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "catalog.sqlite3"
RAW_DIR = ROOT / "raw" / "pqi_acquisition_2025_detail_pages" / "20261125"
REPORT = ROOT / "audit_private_grade_lower_bounds_20261207.json"
SOURCE_ID = "pqi-acquisition-2025-20261125"
KST = timezone(timedelta(hours=9))


def candidates(connection: sqlite3.Connection) -> list[dict]:
    connection.row_factory = sqlite3.Row
    source = connection.execute(
        "SELECT raw_path,sha256 FROM source_dataset WHERE id=?", (SOURCE_ID,)
    ).fetchone()
    if not source:
        raise ValueError("PQI acquisition source is missing")
    if hashlib.sha256((ROOT / source["raw_path"]).read_bytes()).hexdigest() != source["sha256"]:
        raise ValueError("PQI acquisition list snapshot changed")

    rows = connection.execute(
        "SELECT p.*,q.family,q.status,q.registration_number "
        "FROM private_acquisition_evidence p "
        "JOIN qualification q ON q.id=p.qualification_id "
        "WHERE p.highest_grade_reported_count>1000 "
        "AND p.grade_sum_matches_list=1 ORDER BY p.qualification_id"
    ).fetchall()
    found = []
    for row in rows:
        qid = row["qualification_id"]
        if (row["source_id"] != SOURCE_ID or row["period_year"] != 2025
                or row["family"] != "private" or row["status"] != "등록완료"
                or qid != f"P:{row['registration_number']}"):
            raise ValueError(f"PQI identity or status changed: {qid}")
        detail = json.loads(row["grade_detail_json"])
        detail_id = str(detail["pqi_detail_id"])
        path = RAW_DIR / f"{detail_id}.html.gz"
        raw = gzip.decompress(path.read_bytes())
        digest = hashlib.sha256(raw).hexdigest()
        grades = detail["grade_rows"]
        highest = max(grades, key=lambda grade: grade["count"])
        count = row["highest_grade_reported_count"]
        if (detail["registration_number"] != row["registration_number"]
                or detail["detail_url"] != row["detail_url"]
                or digest != detail["detail_sha256"]
                or highest["count"] != count
                or detail["grade_max_2025"] != count
                or sum(grade["count"] for grade in grades)
                != detail["grade_sum_2025"]
                or detail["grade_sum_2025"] != detail["list_count_2025"]
                or detail["list_count_2025"] != row["annual_reported_count"]):
            raise ValueError(f"PQI grade count or raw snapshot changed: {qid}")
        found.append({
            "qualification_id": qid,
            "lower_bound_count": count,
            "period_end_year": 2025,
            "source_id": SOURCE_ID,
            "source_url": row["detail_url"],
            "source_sha256": digest,
            "raw_path": path.relative_to(ROOT).as_posix(),
            "grade": highest["grade"],
            "annual_reported_count": row["annual_reported_count"],
        })
    return found


def apply(connection: sqlite3.Connection, found: list[dict]) -> dict[str, int]:
    result = {"inserted": 0, "upgraded": 0, "already_verified": 0}
    with connection:
        for entry in found:
            qid = entry["qualification_id"]
            existing = connection.execute(
                "SELECT verdict FROM qualification_acquisition_evidence "
                "WHERE qualification_id=?", (qid,)
            ).fetchone()
            if existing and existing["verdict"] == "over_1000_verified":
                result["already_verified"] += 1
                continue
            if existing and existing["verdict"] == "at_or_below_1000_verified":
                raise ValueError(f"Contradictory acquisition evidence: {qid}")
            breakdown = json.dumps({
                "method": "single_pqi_grade_year_lower_bound",
                "year": 2025,
                "grade": entry["grade"],
                "grade_acquirers": entry["lower_bound_count"],
                "annual_all_grades": entry["annual_reported_count"],
                "note": "Do not sum grades or years to infer distinct acquirers.",
            }, ensure_ascii=False, sort_keys=True)
            values = (
                qid, entry["lower_bound_count"], 2025, SOURCE_ID,
                entry["source_url"], entry["source_sha256"],
                "over_1000_verified", breakdown,
            )
            if existing:
                connection.execute(
                    "UPDATE qualification_acquisition_evidence SET "
                    "lower_bound_count=?,period_end_year=?,source_id=?,"
                    "source_url=?,source_sha256=?,verdict=?,breakdown_json=? "
                    "WHERE qualification_id=?", (*values[1:], qid)
                )
                result["upgraded"] += 1
            else:
                connection.execute(
                    "INSERT INTO qualification_acquisition_evidence "
                    "(qualification_id,lower_bound_count,period_end_year,"
                    "source_id,source_url,source_sha256,verdict,breakdown_json) "
                    "VALUES (?,?,?,?,?,?,?,?)", values
                )
                result["inserted"] += 1
        if connection.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("Catalog foreign key check failed")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DATABASE)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    with sqlite3.connect(args.database, timeout=30) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        found = candidates(connection)
        result = apply(connection, found) if args.apply else {
            "inserted": 0, "upgraded": 0, "already_verified": 0,
        }
    report = {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "source_id": SOURCE_ID,
        "definition": "A single official 2025 grade count above 1,000 proves a conservative lower bound; no grades or years were summed.",
        "candidate_count": len(found),
        "applied": args.apply,
        "result": result,
        "entries": found,
    }
    if args.apply:
        REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "applied": args.apply, "candidate_count": len(found), **result,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
