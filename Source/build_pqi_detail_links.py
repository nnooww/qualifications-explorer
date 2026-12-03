"""Build direct PQI registration links from the latest verified current-list snapshot.

The PQI search HTML links each registration to ``detail('<qulId>')``. The
snapshot contains that ID for every search row. This script checks the raw
snapshot hash, every current database registration, and optionally samples
the live detail pages before creating a compact runtime lookup.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "catalog.sqlite3"
OUTPUT = ROOT / "pqi_detail_links.json"
AUDIT = ROOT / "audit_pqi_detail_links.json"
KST = timezone(timedelta(hours=9))
LIST_URL = "https://www.pqi.or.kr/inf/qul/infQulList.do"
DETAIL_URL = "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId={}"


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_current() -> tuple[dict, dict, str, str]:
    with closing(sqlite3.connect(DATABASE)) as connection:
        connection.row_factory = sqlite3.Row
        source = connection.execute(
            "SELECT id,raw_path,sha256,raw_row_count,retrieved_at_kst "
            "FROM source_dataset WHERE id LIKE 'pqi_current_%' "
            "ORDER BY retrieved_at_kst DESC LIMIT 1"
        ).fetchone()
        if not source:
            raise ValueError("No current PQI search-list snapshot is in the catalog")
        source = dict(source)
        current = {
            row["id"]: (row["name"], row["managing_body"], row["source_id"])
            for row in connection.execute(
                "SELECT id,name,managing_body,source_id FROM qualification "
                "WHERE family='private' AND status='등록완료'"
            )
        }
    raw_path = (ROOT / source["raw_path"]).resolve()
    if not raw_path.is_relative_to(ROOT) or not raw_path.is_file():
        raise ValueError("PQI snapshot path is outside the project or missing")
    raw = raw_path.read_bytes()
    raw_sha = digest(raw)
    if raw_sha != source["sha256"]:
        raise ValueError("PQI snapshot SHA-256 differs from catalog evidence")
    snapshot = json.loads(raw)
    records = snapshot["records"]
    if (snapshot["total"] != len(records) or len(records) != source["raw_row_count"]
            or snapshot["retrieved_at_kst"] != source["retrieved_at_kst"]
            or snapshot["source_url"] != LIST_URL):
        raise ValueError("PQI snapshot metadata does not match the catalog")
    if snapshot["retrieved_at_kst"][:10] != datetime.now(KST).date().isoformat():
        raise ValueError("Refresh the PQI current list today before building release links")
    by_qualification = {}
    records_by_id = {}
    detail_ids = set()
    for record in records:
        number, detail_id = record["registration_number"], record["pqi_detail_id"]
        if (not re.fullmatch(r"\d{4}-\d{1,6}", number)
                or not isinstance(detail_id, str) or not detail_id.isdigit()):
            raise ValueError(f"PQI registration/detail ID is incomplete: {number}")
        identifier = "P:" + number
        if identifier in by_qualification or detail_id in detail_ids:
            raise ValueError(f"Duplicate PQI registration or detail ID: {identifier}")
        by_qualification[identifier] = detail_id
        records_by_id[identifier] = record
        detail_ids.add(detail_id)
    if set(by_qualification) != set(current):
        raise ValueError("PQI snapshot registrations differ from current catalog")
    for identifier, record in records_by_id.items():
        if current[identifier] != (record["name"], record["managing_body"], source["id"]):
            raise ValueError(f"Current PQI identity differs from catalog: {identifier}")
    return source, by_qualification, raw_sha, records_by_id


def online_samples(records: list[dict]) -> list[dict]:
    with requests.Session() as session:
        session.headers.update({"User-Agent": "Qualifications-catalog/1.0 (official PQI link verification)"})
        listing = session.get(LIST_URL, timeout=25)
        listing.raise_for_status()
        results = []
        for record in records:
            detail_id = record["pqi_detail_id"]
            url = DETAIL_URL.format(detail_id)
            response = session.get(url, timeout=25)
            response.raise_for_status()
            if response.url != url:
                raise ValueError(f"PQI detail redirected unexpectedly: {url}")
            content = response.content
            text = BeautifulSoup(content, "html.parser").get_text(" ", strip=True)
            if record["registration_number"] not in text or record["name"] not in text:
                raise ValueError(f"PQI detail identity not visible on official page: {url}")
            results.append({
                "registration_number": record["registration_number"],
                "name": record["name"],
                "detail_id": detail_id,
                "url": url,
                "http_status": response.status_code,
                "response_sha256": digest(content),
                "registration_and_name_visible": True,
            })
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-online", action="store_true")
    args = parser.parse_args()
    source, by_qualification, raw_sha, records_by_id = load_current()
    identifiers = sorted(by_qualification)
    sample_indexes = sorted(set((0, len(identifiers) // 4, len(identifiers) // 2,
                                 len(identifiers) * 3 // 4, len(identifiers) - 1)))
    samples = online_samples([records_by_id[identifiers[index]] for index in sample_indexes]) \
        if args.verify_online else []
    created_at = datetime.now(KST).isoformat(timespec="seconds")
    output = {
        "source_id": source["id"],
        "snapshot_retrieved_at_kst": source["retrieved_at_kst"],
        "snapshot_sha256": raw_sha,
        "url_template": DETAIL_URL,
        "by_qualification": dict(sorted(by_qualification.items())),
    }
    OUTPUT.write_text(json.dumps(output, ensure_ascii=False, separators=(",", ":")) + "\n",
                      encoding="utf-8")
    audit = {
        "checked_at_kst": created_at,
        "snapshot_path": source["raw_path"],
        "snapshot_sha256": raw_sha,
        "snapshot_retrieved_at_kst": source["retrieved_at_kst"],
        "current_registrations": len(by_qualification),
        "unique_detail_ids": len(set(by_qualification.values())),
        "database_identity_mismatches": 0,
        "sample_count": len(samples),
        "live_samples": samples,
        "output_sha256": digest(OUTPUT.read_bytes()),
    }
    AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: audit[key] for key in ("current_registrations", "unique_detail_ids",
                                                   "sample_count", "database_identity_mismatches")},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
