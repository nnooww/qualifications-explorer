"""Keep KKF annual statistics without treating two-year sums as unique holders."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from build_exam_events import upsert_source

ROOT = Path(__file__).resolve().parent
AUDIT = ROOT / "audit_kkf_cumulative_2024_2025.json"
SOURCE_ID = "kkf-official-acquisitions-2024-2025-20261203"
KST = timezone(timedelta(hours=9))
ISSUER = "사단법인한국애견연맹"
QUALIFICATIONS = {
    "P:2008-0203": {
        "name": "핸들러", "file": "kkf_handler_statistics_proxy_20261203.txt",
        "url": "https://www.thekkf.or.kr/new_home/05_license/02.dog_handler.php",
        "sha256": "c2b85ba633b8a5acb07baad39337201a4ab8c436dfebed3e065956161487ad09",
        "expected": {2025: 839, 2024: 972},
        "caveat": "Issuer introduction has a registration-number typo (2014-1578 is Handler Judge); PQI identity is P:2008-0203 and its 2025 acquisitions match 839.",
    },
    "P:2008-0202": {
        "name": "훈련사", "file": "kkf_trainer_statistics_proxy_20261203.txt",
        "url": "https://www.thekkf.or.kr/new_home/05_license/03.dog_trainer.php",
        "sha256": "d1b3eb1526d39d64b02e7a65e7ac4f7ed48f13d9e587c8cf6a149d6c5e8b8a04",
        "expected": {2025: 636, 2024: 583},
        "caveat": None,
    },
    "P:2017-004402": {
        "name": "반려동물종합관리사", "file": "kkf_companion_statistics_proxy_20261203.txt",
        "url": "https://www.thekkf.or.kr/m/05_license/guide_license.php",
        "sha256": "83a3bab5466075b13e9644e5d1a93223081dd072e43a176cbc374f4291b35d74",
        "expected": {2025: 668, 2024: 732},
        "caveat": None,
    },
}


def read_counts(qid: str, record: dict) -> dict[int, int]:
    path = ROOT / "raw" / record["file"]
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != record["sha256"]:
        raise ValueError(f"KKF statistics snapshot changed: {qid}")
    text = data.decode("utf-8")
    if f"URL Source: {record['url']}" not in text or "최신 5년간 자격시험 통계" not in text:
        raise ValueError(f"Wrong KKF statistics source: {qid}")
    if qid == "P:2008-0203":
        if "2014-1578" not in text:
            raise ValueError("Handler issuer typo no longer present; re-review identity")
    elif qid[2:] not in text:
        raise ValueError(f"KKF statistics page missing registration {qid}")
    counts = {2025: 0, 2024: 0}
    active_year = None
    in_table = False
    for line in text.splitlines():
        if "최신 5년간 자격시험 통계" in line:
            in_table = True
            continue
        if not in_table or not line.startswith("|"):
            continue
        parts = [part.strip() for part in line.strip().strip("|").split("|")]
        if len(parts) not in (4, 5):
            continue
        if parts[0] in ("2025", "2024", "2023"):
            if parts[0] == "2023":
                break
            active_year = int(parts[0])
        elif parts[0] == "합계":
            continue
        acquired = parts[3 if len(parts) == 5 else 2].replace(",", "")
        if active_year in counts and acquired.isdigit():
            counts[active_year] += int(acquired)
    if counts != record["expected"]:
        raise ValueError(f"KKF reviewed acquisition counts changed: {qid} {counts}")
    return counts


def build_report(connection: sqlite3.Connection) -> dict:
    rows = []
    for qid, record in QUALIFICATIONS.items():
        identity = connection.execute(
            "SELECT name,managing_body,registration_number,status,family FROM qualification WHERE id=?",
            (qid,),
        ).fetchone()
        if identity != (record["name"], ISSUER, qid[2:], "등록완료", "private"):
            raise ValueError(f"KKF PQI identity changed: {qid} {identity}")
        annual = connection.execute(
            "SELECT annual_reported_count FROM private_acquisition_evidence WHERE qualification_id=? AND period_year=2025",
            (qid,),
        ).fetchone()
        counts = read_counts(qid, record)
        if annual != (counts[2025],):
            raise ValueError(f"KKF/PQI 2025 acquisition mismatch: {qid} {annual}")
        rows.append({"qualification_id": qid, "name": record["name"],
                     "source_url": record["url"], "raw_path": f"raw/{record['file']}",
                     "sha256": record["sha256"], "annual_counts": counts,
                     "largest_reported_annual_count": max(counts.values()),
                     "lower_bound_count": 0, "caveat": record["caveat"]})
    return {"checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
            "source_id": SOURCE_ID,
            "method": "Issuer's 2024 and 2025 counts are annual, not a verified cumulative distinct-person total. No annual rows are summed for the 1,000-person gate.",
            "verdict": "current_total_unknown", "rows": rows}


def apply(connection: sqlite3.Connection, report: dict) -> None:
    if report["verdict"] != "current_total_unknown" or any(
            row["lower_bound_count"] != 0 for row in report["rows"]):
        raise ValueError("KKF annual counts cannot prove a distinct-person total")
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        handler = QUALIFICATIONS["P:2008-0203"]
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "한국애견연맹 자격시험 취득현황 2024~2025 (핸들러·훈련사·반려동물종합관리사)",
            "provider": ISSUER,
            "source_url": handler["url"],
            "raw_path": f"raw/{handler['file']}",
            "retrieved_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
            "source_modified_at": None,
            "sha256": handler["sha256"],
            "rows": len(report["rows"]),
        })
        for row in report["rows"]:
            connection.execute(
                """INSERT INTO qualification_acquisition_evidence
                (qualification_id,lower_bound_count,period_end_year,source_id,
                 source_url,source_sha256,verdict,breakdown_json)
                VALUES (?,?,?,?,?,?,?,?)
                ON CONFLICT(qualification_id) DO UPDATE SET
                  lower_bound_count=excluded.lower_bound_count,
                  period_end_year=excluded.period_end_year,
                  source_id=excluded.source_id,
                  source_url=excluded.source_url,
                  source_sha256=excluded.source_sha256,
                  verdict=excluded.verdict,
                  breakdown_json=excluded.breakdown_json""",
                (row["qualification_id"], row["lower_bound_count"], 2025,
                 SOURCE_ID, row["source_url"], row["sha256"], report["verdict"],
                 json.dumps({"annual_counts": row["annual_counts"],
                             "largest_reported_annual_count": row["largest_reported_annual_count"],
                             "method": report["method"], "caveat": row["caveat"]},
                            ensure_ascii=False)),
            )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    with sqlite3.connect(args.database, timeout=30) as connection:
        report = build_report(connection)
        if args.apply:
            apply(connection, report)
    report["applied"] = args.apply
    AUDIT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"applied": args.apply, "verdict": report["verdict"],
                      "lower_bounds": {r["qualification_id"]: r["lower_bound_count"]
                                       for r in report["rows"]}}, ensure_ascii=False))


if __name__ == "__main__":
    main()
