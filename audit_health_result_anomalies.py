"""Explain source-supplied past result dates that precede their exam dates."""

from __future__ import annotations

import csv
import hashlib
import json
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "web"))
import server  # noqa: E402


SOURCE_ID = "15061941"
RAW = ROOT / "raw" / "health_exam_schedule.csv"
OUTPUT = ROOT / "audit_health_result_anomalies_20261201.json"
KST = timezone(timedelta(hours=9))


def audit() -> dict:
    sha = hashlib.sha256(RAW.read_bytes()).hexdigest()
    with RAW.open(encoding="cp949", newline="") as stream:
        source_rows = dict(enumerate(csv.DictReader(stream), start=2))
    with closing(sqlite3.connect(ROOT / "catalog.sqlite3")) as connection:
        connection.row_factory = sqlite3.Row
        source = connection.execute(
            "SELECT sha256,source_url FROM source_dataset WHERE id=?", (SOURCE_ID,)
        ).fetchone()
        if source is None or source["sha256"] != sha:
            raise ValueError("Official health-schedule CSV does not match catalog source hash")
        rows = connection.execute(
            "SELECT * FROM exam_event WHERE source_id=? AND result_date<exam_start "
            "ORDER BY source_row", (SOURCE_ID,)
        ).fetchall()
        if len(rows) != 4:
            raise ValueError(f"Expected four known source anomalies, found {len(rows)}")
        today = datetime.now(KST).date().isoformat()
        entries = []
        for row in rows:
            raw = source_rows[row["source_row"]]
            if (raw["시험일"] != row["exam_start"]
                    or raw["합격자발표예정일"] != row["result_date"]
                    or json.loads(row["raw_payload_json"]) != raw):
                raise ValueError(f"Imported dates do not match source row {row['source_row']}")
            if row["exam_start"] >= today:
                raise ValueError(f"Source anomaly is no longer historical: {row['id']}")
            displayed = server.event_dict(row)
            if not displayed["needs_review"] or not displayed["quality_issue"]:
                raise ValueError(f"Source anomaly not flagged in API: {row['id']}")
            same_round = connection.execute(
                "SELECT id,exam_start,result_date FROM exam_event "
                "WHERE source_id=? AND schedule_year=? AND round_label=? "
                "AND qualification_name='의지·보조기기사' AND id<>?",
                (SOURCE_ID, row["schedule_year"], row["round_label"], row["id"]),
            ).fetchone()
            entries.append({
                "event_id": row["id"],
                "source_row": row["source_row"],
                "exam_title": row["exam_title"],
                "exam_start": row["exam_start"],
                "source_announced_result": row["result_date"],
                "same_round_general_exam": dict(same_round) if same_round else None,
                "api_needs_review": displayed["needs_review"],
                "api_quality_issue": displayed["quality_issue"],
                "interpretation": (
                    "The source's practical-exam result date falls between its written "
                    "and practical exams; it cannot be treated as the practical result."
                    if row["phase"] == "practical" else
                    "The source prints a result date before the exam; the correct date is unknown."
                ),
            })
    frontend = (ROOT / "web" / "public" / "app.js").read_text(encoding="utf-8")
    if ("const invalidResult = event.result_date && event.exam_start" not in frontend
            or "invalidResult ? '원본 날짜 확인 필요'" not in frontend):
        raise ValueError("Frontend no longer suppresses invalid result dates")
    return {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "source_url": source["source_url"],
        "raw_path": str(RAW.relative_to(ROOT)).replace("\\", "/"),
        "raw_sha256": sha,
        "source_encoding": "cp949",
        "anomalies": entries,
        "frontend_invalid_result_hidden": True,
        "decision": "Keep the exact source in raw_payload_json and flag it in the API. "
                    "The frontend hides these four invalid announcement dates. "
                    "Do not invent or substitute a corrected result date. "
                    "All four exams are historical and cannot become a next exam.",
        "database_writes": 0,
    }


if __name__ == "__main__":
    result = audit()
    OUTPUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                      encoding="utf-8")
    print(f"Audited {len(result['anomalies'])} source anomalies; no database changes")
