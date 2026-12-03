"""Fill blank technical descriptions with the same official CSV's duty text."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
STAGE = ROOT / "audit_national_technical_duty_overviews_20261201.json"
MANIFEST = ROOT / "manifest.json"


def official_sources() -> dict[str, dict]:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    return {
        dataset["id"]: dataset for dataset in manifest["datasets"]
        if dataset["slug"].startswith("national_technical_")
    }


def source_duties(sources: dict[str, dict]) -> dict[tuple[str, str], list[str]]:
    found: dict[tuple[str, str], list[str]] = {}
    for source in sources.values():
        raw = (ROOT / source["raw_path"]).read_bytes()
        if hashlib.sha256(raw).hexdigest() != source["sha256"]:
            raise ValueError(f"Official CSV hash changed: {source['slug']}")
        with (ROOT / source["raw_path"]).open("r", encoding=source["encoding"], newline="") as stream:
            for row in csv.DictReader(stream):
                if row["항목"] == "수행직무" and row["내용"].strip():
                    found.setdefault((source["id"], row["종목명"]), []).append(row["내용"].strip())
    return found


def collect(connection: sqlite3.Connection) -> dict:
    sources = official_sources()
    duties = source_duties(sources)
    rows = connection.execute(
        "SELECT id,name,grade,source_id,job_duties FROM qualification "
        "WHERE family='national_technical' AND NULLIF(TRIM(overview),'') IS NULL "
        "AND NULLIF(TRIM(job_duties),'') IS NOT NULL ORDER BY id"
    ).fetchall()
    staged = []
    for identifier, name, grade, source_id, duty in rows:
        if source_id not in sources or identifier != f"NT:{grade}:{name}":
            continue
        candidates = duties.get((source_id, name), [])
        if len(candidates) != 1 or candidates[0] != duty.strip():
            raise ValueError(f"Official duty and exact catalog identity differ: {identifier}")
        staged.append({
            "id": identifier, "name": name, "grade": grade,
            "source_id": source_id,
            "source_url": sources[source_id]["source_url"],
            "source_raw_path": sources[source_id]["raw_path"],
            "source_sha256": sources[source_id]["sha256"],
            "overview": candidates[0],
        })
    return {
        "checked_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "source_licenses": "각 한국산업인력공단 국가기술자격 종목 CSV: 공공데이터포털 이용허락범위 제한 없음",
        "staged": len(staged), "rows": staged,
    }


def apply(connection: sqlite3.Connection, stage: dict) -> int:
    with connection:
        for row in stage["rows"]:
            result = connection.execute(
                "UPDATE qualification SET overview=? "
                "WHERE id=? AND name=? AND grade=? AND source_id=? "
                "AND family='national_technical' "
                "AND NULLIF(TRIM(overview),'') IS NULL AND job_duties=?",
                (row["overview"], row["id"], row["name"], row["grade"],
                 row["source_id"], row["overview"]),
            )
            if result.rowcount != 1:
                raise ValueError(f"Catalog row changed after staging: {row['id']}")
    return len(stage["rows"])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DB)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.apply:
        stage = json.loads(STAGE.read_text(encoding="utf-8"))
        with sqlite3.connect(args.database, timeout=30) as connection:
            count = apply(connection, stage)
        stage["applied_at_kst"] = datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds")
        stage["applied"] = count
        STAGE.write_text(json.dumps(stage, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"applied": count}, ensure_ascii=False))
    else:
        with sqlite3.connect(f"file:{args.database.as_posix()}?mode=ro", uri=True, timeout=10) as connection:
            stage = collect(connection)
        STAGE.write_text(json.dumps(stage, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"staged": stage["staged"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
