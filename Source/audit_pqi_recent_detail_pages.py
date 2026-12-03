"""Audit exact-identity PQI detail caches before importing field values.

Date-looking text in 검정시행일정 is a review lead only. It is not a verified
qualification-specific exam notice and is never written to exam_event.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import datetime, timedelta, timezone

from bs4 import BeautifulSoup

from collect_pqi_recent_detail_gaps import (
    AUDIT, CACHE_DIR, DATABASE, DETAIL_LINKS, FIELD_NAMES, ROOT,
    current_targets, read_cache,
)
from enrich_pqi_detail_gaps import BASE_URL, digest, parse_detail


OUTPUT = ROOT / "audit_pqi_recent_detail_pages_20261201.json"
KST = timezone(timedelta(hours=9))
FULL_DATE = re.compile(
    r"(?<!\d)(?:20\d{2}|['’]?\d{2})\s*(?:[./-]|년)\s*"
    r"\d{1,2}\s*(?:[./-]|월)\s*\d{1,2}\s*일?(?!\d)"
)
REGISTRATION_DATE_HEADINGS = {"등록일", "등록일자", "자격등록일", "자격등록일자"}


def audit() -> dict:
    collection = json.loads(AUDIT.read_text(encoding="utf-8"))
    links = json.loads(DETAIL_LINKS.read_text(encoding="utf-8"))
    with closing(sqlite3.connect(DATABASE, timeout=30)) as connection:
        source_id, rows = current_targets(connection)
    if source_id != collection["source_id"] or source_id != links["source_id"]:
        raise ValueError("PQI current snapshot changed since detail collection")
    counts = Counter()
    potential = Counter()
    date_candidates = []
    registration_date_pages = []
    failures = []
    page_hashes = {}
    for code, record in sorted(rows.items()):
        try:
            raw = read_cache(code, record, verify=False)
            if raw is None:
                counts["cache_missing"] += 1
                continue
            parsed = parse_detail(raw, code, record["name"], record["managing_body"])
            counts["identity_verified"] += 1
            page_hashes[code] = digest(raw)
            for field in FIELD_NAMES:
                if not str(record.get(field) or "").strip() and parsed[field]:
                    potential[field] += 1
            schedule_text = parsed["schedule_cell_text"]
            if schedule_text:
                counts["nonempty_schedule_cells"] += 1
            if parsed["schedule_pointers"]:
                counts["schedule_cells_with_links"] += 1
            if FULL_DATE.search(schedule_text):
                date_candidates.append({
                    "registration_number": code,
                    "name": record["name"],
                    "official_detail_url": BASE_URL.format(links["by_qualification"][record["id"]]),
                    "cell_text": schedule_text[:2000],
                    "links": parsed["schedule_pointers"],
                    "review_status": "날짜 후보, 자격별 공식 공고 확인 전",
                })
            soup = BeautifulSoup(raw.decode("utf-8"), "html.parser")
            headings = [heading.get_text(" ", strip=True) for heading in soup.select("th, dt")]
            if any(heading in REGISTRATION_DATE_HEADINGS for heading in headings):
                registration_date_pages.append(code)
        except Exception as error:
            failures.append({"registration_number": code, "error": str(error)})
    summary = {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "source_id": source_id,
        "target_count": len(rows),
        "identity_verified": counts["identity_verified"],
        "cache_missing": counts["cache_missing"],
        "blank_field_fill_potential": dict.fromkeys(FIELD_NAMES, 0) | dict(potential),
        "raw_sha256_by_registration": page_hashes,
        "nonempty_schedule_cells": counts["nonempty_schedule_cells"],
        "schedule_cells_with_links": counts["schedule_cells_with_links"],
        "date_text_candidates": date_candidates,
        "registration_date_heading_pages": registration_date_pages,
        "failures": failures,
        "interpretation": "Dates in PQI detail cells are leads only. Do not import an exam date without its qualification-specific official notice.",
    }
    OUTPUT.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


if __name__ == "__main__":
    result = audit()
    print(json.dumps({
        "target_count": result["target_count"],
        "identity_verified": result["identity_verified"],
        "cache_missing": result["cache_missing"],
        "blank_field_fill_potential": result["blank_field_fill_potential"],
        "nonempty_schedule_cells": result["nonempty_schedule_cells"],
        "schedule_cells_with_links": result["schedule_cells_with_links"],
        "date_text_candidates": len(result["date_text_candidates"]),
        "registration_date_heading_pages": len(result["registration_date_heading_pages"]),
        "failures": len(result["failures"]),
    }, ensure_ascii=False))
