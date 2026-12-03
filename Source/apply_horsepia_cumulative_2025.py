"""Apply Horsepia's latest published completed-cohort totals for three national licences."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from build_exam_events import upsert_source


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
RAW = ROOT / "raw" / "horsepia_cumulative_table_20261125.txt"
AUDIT = ROOT / "audit_horsepia_cumulative_2025.json"
URL = "https://horsepia.com/hp/pa/hq/HQ0010C_001_001_001.do"
SOURCE_ID = "horsepia-national-horse-cumulative-through-2025"
SHA256 = "16137518a157e2ba3d54436aa40d5f06b6a6be5da389a228c1e13b38f86494e5"
EXPECTED = {"말조련사": 758, "장제사": 109, "재활승마지도사": 490}


def verified_totals() -> dict[str, int]:
    raw = RAW.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SHA256:
        raise ValueError("Horsepia extracted table snapshot changed")
    text = raw.decode("utf-8")
    if URL not in text or "14회 (2025)" not in text:
        raise ValueError("Wrong Horsepia source or coverage")
    found = {}
    for line in text.splitlines():
        name = line.split(" | ", 1)[0]
        if name not in EXPECTED:
            continue
        counts = [int(value.replace(",", "")) for value in line.split(" | ")[1:]]
        if len(counts) != 15 or sum(counts[:-1]) != counts[-1]:
            raise ValueError(f"Invalid Horsepia cumulative row: {name}")
        found[name] = counts[-1]
    if found != EXPECTED or any(total > 1000 for total in found.values()):
        raise ValueError(f"Horsepia counts do not match reviewed values: {found}")
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    totals = verified_totals()
    report = {
        "source_id": SOURCE_ID,
        "source_url": URL,
        "snapshot": str(RAW.relative_to(ROOT)).replace("\\", "/"),
        "snapshot_type": "Official page rendered table text, not raw HTML; direct HTML fetch was intermittently rejected. Counts cross-checked against the page itself.",
        "source_sha256": SHA256,
        "completed_cohorts_through": 2025,
        "counts": totals,
        "verdict": "at_or_below_1000_verified",
        "caveat": "Horsepia's table was still through 2025 on 2026-11-25. The 2026 practical pass list was published but final qualification eligibility review was pending; recheck the cumulative total after the site updates the completed cohort.",
        "applied": args.apply,
    }
    with sqlite3.connect(DB, timeout=30) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        for name in totals:
            qid = f"NP:{name}"
            if connection.execute("SELECT id,name,family FROM qualification WHERE id=?", (qid,)).fetchone() != (qid, name, "national_professional"):
                raise ValueError(f"Qualification identity mismatch: {name}")
        if args.apply:
            with connection:
                upsert_source(connection, {
                    "id": SOURCE_ID, "title": "말산업 관련 국가자격별 취득현황, 1~14회",
                    "provider": "한국마사회", "source_url": URL,
                    "raw_path": report["snapshot"],
                    "retrieved_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
                    "source_modified_at": None, "sha256": SHA256, "rows": 3,
                })
                for name, total in totals.items():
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
                        (f"NP:{name}", total, 2025, SOURCE_ID, URL, SHA256,
                         report["verdict"],
                         json.dumps({"name": name, "total": total, "coverage": "2012–2025",
                                     "source_snapshot_type": report["snapshot_type"],
                                     "caveat": report["caveat"]}, ensure_ascii=False)),
                    )
    AUDIT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"applied": args.apply, "counts": totals}, ensure_ascii=False))


if __name__ == "__main__":
    main()
