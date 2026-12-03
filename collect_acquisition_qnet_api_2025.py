"""Add 2025 Q-Net cumulative acquisition evidence for yearbook-unmatched IDs.

The official getMajorList API reports accumAcquCnt by Q-Net item code and
major-related category. Take the largest single category as a conservative
lower bound; this collector adds only IDs above 1,000 that the statistical
yearbook collector did not already match. A 2025 count <=1,000 is never a
current low-volume exclusion.

Refresh raw/qnet_getMajorList_2025.xml from the documented API with a
locally held DATA_GO_KR_SERVICE_KEY; do not store the key in a URL or audit.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import xml.etree.ElementTree as ET
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from collect_acquisition_yearbook_2025 import ROOT, THRESHOLD

RAW = ROOT / "raw" / "qnet_getMajorList_2025.xml"
AUDIT = ROOT / "audit_acquisition_qnet_api_2025.json"
DOC_URL = "https://www.data.go.kr/data/15039800/openapi.do"
API_URL = "http://openapi.q-net.or.kr/api/service/rest/InquiryQualRelaPtcondSVC/getMajorList"
SOURCE_ID = "qnet-acquisition-major-2025"
EXPECTED_SHA256 = "cb5f57179d3db49e8814b1748a63a2e1ad2c643b6a64c4182273761af1c23827"


def parse_raw() -> dict[str, list[dict]]:
    data = RAW.read_bytes()
    if hashlib.sha256(data).hexdigest() != EXPECTED_SHA256:
        raise ValueError("Q-Net API raw file changed; review before importing")
    root = ET.fromstring(data)
    if root.findtext("./header/resultCode") != "00" or root.findtext("./body/totalCount") != "1006":
        raise ValueError("Unexpected Q-Net API response")
    grouped: dict[str, list[dict]] = defaultdict(list)
    for item in root.findall("./body/items/item"):
        row = {element.tag: element.text for element in item}
        if row.get("statisYy") != "2025" or row.get("mjrYnCcd") not in {"Y", "N"}:
            raise ValueError("Unexpected statistical year or major category")
        count = row.get("accumAcquCnt")
        if count is None or not count.isdigit():
            raise ValueError("Invalid cumulative acquisition count")
        grouped[row["jmCd"]].append(row)
    if len(grouped) != 981:
        raise ValueError("Unexpected Q-Net code count")
    return grouped


def collect(connection: sqlite3.Connection) -> dict:
    grouped = parse_raw()
    mapping = dict(connection.execute("""
        SELECT qnet_code, qualification_id FROM qnet_catalog_map
        WHERE family='national_technical' AND match_method='exact_family_name'
          AND same_family_candidate_count=1
    """))
    existing = {row[0] for row in connection.execute(
        "SELECT qualification_id FROM qualification_acquisition_evidence WHERE source_id<>?",
        (SOURCE_ID,),
    )}
    new_high = []
    pending_low = []
    for code, rows in grouped.items():
        identifier = mapping.get(code)
        if identifier is None or identifier in existing:
            continue
        single_category_lower_bound = max(int(row["accumAcquCnt"]) for row in rows)
        record = {
            "qualification_id": identifier, "qnet_code": code,
            "lower_bound_count": single_category_lower_bound,
            "period_end_year": 2025,
            "source_url": DOC_URL,
            "verdict": ("over_1000_verified" if single_category_lower_bound > THRESHOLD
                        else "current_total_unknown"),
            "category_counts": [{"major_related": row["mjrYnCcd"],
                                 "count": int(row["accumAcquCnt"]),
                                 "source_name": row.get("jmNm"),
                                 "grade": row.get("grdNm")}
                                for row in rows],
        }
        (new_high if record["verdict"] == "over_1000_verified" else pending_low).append(record)
    if len(new_high) != 15 or len(pending_low) != 1:
        raise ValueError(f"Unexpected Q-Net API gap coverage: {len(new_high)}, {len(pending_low)}")
    return {"source_url": DOC_URL, "endpoint": API_URL,
            "source_sha256": EXPECTED_SHA256,
            "period_end_year": 2025,
            "current_2026_api_note": "2026 baseYY returned resultCode 00 with totalCount 0 on 2026-11-25; no current <=1,000 exclusion is supported",
            "api_codes": len(grouped), "mapped_new_over_1000": len(new_high),
            "mapped_new_pending": len(pending_low),
            "excluded_now": 0,
            "new_over_1000": sorted(new_high, key=lambda row: row["qualification_id"]),
            "new_pending": pending_low}


def apply(connection: sqlite3.Connection, audit: dict) -> None:
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        connection.execute("""
            INSERT INTO source_dataset
            (id,title,provider,source_url,raw_path,retrieved_at_kst,
             source_modified_at,sha256,raw_row_count)
            VALUES (?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET
                title=excluded.title,provider=excluded.provider,
                source_url=excluded.source_url,raw_path=excluded.raw_path,
                retrieved_at_kst=excluded.retrieved_at_kst,
                source_modified_at=excluded.source_modified_at,
                sha256=excluded.sha256,raw_row_count=excluded.raw_row_count
        """, (SOURCE_ID, "국가기술자격 전공별 2025 누적 취득자 현황", "한국산업인력공단",
              DOC_URL, str(RAW.relative_to(ROOT)).replace("\\", "/"),
              datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
              "2025", EXPECTED_SHA256, audit["api_codes"]))
        connection.execute(
            "DELETE FROM qualification_acquisition_evidence WHERE source_id=?", (SOURCE_ID,)
        )
        connection.executemany("""
            INSERT INTO qualification_acquisition_evidence
            (qualification_id,lower_bound_count,period_end_year,source_id,
             source_url,source_sha256,verdict,breakdown_json)
            VALUES (?,?,?,?,?,?,?,?)
        """, [(
            row["qualification_id"], row["lower_bound_count"], 2025,
            SOURCE_ID, DOC_URL, EXPECTED_SHA256, row["verdict"],
            json.dumps({"qnet_code": row["qnet_code"],
                        "category_counts": row["category_counts"]}, ensure_ascii=False),
        ) for row in audit["new_over_1000"]])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    with sqlite3.connect(args.database, timeout=60) as connection:
        audit = collect(connection)
        if args.apply:
            apply(connection, audit)
    AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"applied": args.apply, "new_over_1000": audit["mapped_new_over_1000"],
                      "new_pending": audit["mapped_new_pending"], "excluded": 0}))


if __name__ == "__main__":
    main()
