"""Check every Q-Net mapped credential with no saved future date via the local live API."""

from __future__ import annotations

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

import requests


ROOT = Path(__file__).resolve().parent
BASE = "http://127.0.0.1:8765/api/qualifications/"
KST = timezone(timedelta(hours=9))


def check(entry: dict) -> dict:
    identifier = entry["id"]
    try:
        response = requests.get(BASE + quote(identifier, safe=""), timeout=45)
        response.raise_for_status()
        payload = response.json()
        item = payload["qualification"]
        live = [event for event in payload["exam_events"]
                if event.get("source_id") == "qnet-integrated-live"
                and event.get("exam_start")]
        return {
            "id": identifier,
            "name": entry["name"],
            "lookup_status": item["schedule_lookup"]["status"],
            "checked_at_kst": item["schedule_lookup"].get("checked_at_kst"),
            "next_exam_start": item.get("next_exam_start"),
            "next_exam_end": item.get("next_exam_end"),
            "live_events": live,
        }
    except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
        return {"id": identifier, "name": entry["name"], "error": str(exc)}


def main() -> None:
    audit = json.loads((ROOT / "schedule_coverage_audit.json").read_text(encoding="utf-8"))
    with sqlite3.connect(ROOT / "catalog.sqlite3") as connection:
        entries = [entry for entry in audit["national_without_saved_future_exam"]
                   if connection.execute(
                       "SELECT 1 FROM qnet_catalog_map WHERE qualification_id=?", (entry["id"],)
                   ).fetchone()]
    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(check, entries))
    output = {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "source_url": "https://www.data.go.kr/data/15074408/openapi.do",
        "scope": "Q-Net mapped credentials with no saved future or ongoing exam when audit_schedule_coverage.py last ran",
        "limitation": "An empty API response means no exam date in the queried API years, not that the credential has been abolished or will never hold another exam. Official notices outside the API must be checked separately.",
        "checked": len(results),
        "statuses": {status: sum(1 for row in results if row.get("lookup_status") == status)
                     for status in sorted({row.get("lookup_status") for row in results if row.get("lookup_status")})},
        "future_date_results": sum(bool(row.get("next_exam_start")) for row in results),
        "results": results,
    }
    target = ROOT / "audit_qnet_missing_live_20261125.json"
    target.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in output.items() if key != "results"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
