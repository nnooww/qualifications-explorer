"""Compare KPC's current 2027 schedule page with stored 2027 PDF events.

The page renders its table from embedded JavaScript, so ordinary HTML table
parsers see no rows. This audit compares only the four fields published on the
live page. The PDF's admission-ticket date is outside this comparison.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests


ROOT = Path(__file__).resolve().parent
PAGE_URL = "https://license.kpc.or.kr/nasec/rceptexmncnfirm/selectExprschdul.do?year=2027"
GROUP_IDS = [
    ("2008-0191",),
    ("2008-0192", "2012-0697"),
    ("2014-5715",),
    ("2025-007004",),
    ("2024-002196",),
    ("2025-006210",),
    ("2013-0384",),
    ("2008-0193", "2008-0194", "2008-0195", "2008-0196"),
    ("2011-0461",),
    ("2017-002743",),
    ("2018-005136",),
]
GROUP_RE = re.compile(
    r'\{n:"([^"]+)",a:"[^"]+",t:"[^"]+",o:\[[\s\S]*?\],r:"([^"]+)"\}'
)
DAY_RE = re.compile(r"(?:(\d{2})\.)?(\d{1,2})\.(\d{1,2})")


def parse_day(value: str, default_year: int) -> date:
    match = DAY_RE.search(value.strip())
    if not match:
        raise ValueError(f"Unrecognized KPC date: {value!r}")
    year = 2000 + int(match[1]) if match[1] else default_year
    return date(year, int(match[2]), int(match[3]))


def parse_row(raw: str) -> dict[str, str]:
    round_label, registration, exam, result = raw.split("|")
    exam_day = parse_day(exam, 2027)
    start_raw, end_raw = re.split(r"\s*~\s*", registration)
    registration_start = parse_day(start_raw, 2027)
    if registration_start > exam_day:
        registration_start = parse_day(start_raw, 2026)
    registration_end = parse_day(end_raw, registration_start.year)
    if registration_end < registration_start:
        registration_end = parse_day(end_raw, registration_start.year + 1)
    result_day = parse_day(result, exam_day.year)
    if result_day < exam_day:
        result_day = parse_day(result, exam_day.year + 1)
    return {
        "round_label": round_label.strip(),
        "registration_start": registration_start.isoformat(),
        "registration_end": registration_end.isoformat(),
        "exam_start": exam_day.isoformat(),
        "result_date": result_day.isoformat(),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--html", type=Path, help="Compare a previously saved page")
    parser.add_argument("--audit", type=Path, default=ROOT / "audit_kpc_live_2027.json")
    args = parser.parse_args()

    if args.html:
        html = args.html.read_bytes()
        raw_path = args.html
    else:
        response = requests.get(
            PAGE_URL,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                "Accept-Language": "ko-KR,ko;q=0.9",
                "Referer": "https://license.kpc.or.kr/",
            },
            timeout=30,
        )
        response.raise_for_status()
        html = response.content
        raw_path = ROOT / "raw" / "kpc_2027_live_20261206.html"
        raw_path.write_bytes(html)

    groups = GROUP_RE.findall(html.decode("utf-8"))
    if len(groups) != len(GROUP_IDS):
        raise ValueError(f"Expected {len(GROUP_IDS)} live KPC groups, got {len(groups)}")

    pdf_audit = json.loads((ROOT / "audit_kpc_2027.json").read_text(encoding="utf-8"))
    stored = {
        (event["qualification_id"], event["round_label"]): event
        for event in pdf_audit["events"]
    }
    comparisons: list[dict] = []
    changes: list[dict] = []
    for (group_name, raw_rows), registration_numbers in zip(groups, GROUP_IDS, strict=True):
        for raw_row in raw_rows.split(";"):
            live = parse_row(raw_row)
            for number in registration_numbers:
                qualification_id = f"P:{number}"
                key = (qualification_id, live["round_label"])
                existing = stored.get(key)
                if existing is None:
                    changes.append({"group": group_name, "qualification_id": qualification_id,
                                    "round_label": live["round_label"], "field": "event", "stored": None, "live": live})
                    continue
                comparisons.append({"qualification_id": qualification_id,
                                    "round_label": live["round_label"]})
                for field in ("registration_start", "registration_end", "exam_start", "result_date"):
                    if existing[field] != live[field]:
                        changes.append({"group": group_name, "qualification_id": qualification_id,
                                        "round_label": live["round_label"], "field": field,
                                        "stored": existing[field], "live": live[field]})

    matched_keys = {(item["qualification_id"], item["round_label"]) for item in comparisons}
    missing_from_live = [
        {"qualification_id": qualification_id, "round_label": round_label}
        for qualification_id, round_label in stored if (qualification_id, round_label) not in matched_keys
    ]
    output = {
        "source_page": PAGE_URL,
        "checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "raw_path": str(raw_path.relative_to(ROOT)) if raw_path.is_relative_to(ROOT) else str(raw_path),
        "raw_sha256": hashlib.sha256(html).hexdigest(),
        "live_groups": len(groups),
        "live_schedule_rows": sum(len(rows.split(";")) for _, rows in groups),
        "matched_qualification_events": len(comparisons),
        "stored_qualification_events": len(stored),
        "changes": changes,
        "missing_from_live": missing_from_live,
    }
    args.audit.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: output[key] for key in (
        "live_groups", "live_schedule_rows", "matched_qualification_events",
        "stored_qualification_events", "changes", "missing_from_live")}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
