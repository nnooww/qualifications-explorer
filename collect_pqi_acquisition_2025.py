"""Collect PQI's current private-qualification 2025 acquisition listing.

The public list reports the previous year's acquisitions by registration
number, not all-time distinct holders. Values at or below 1,000 never justify
exclusion. Values above 1,000 need grade-level verification before they can
be used as a lower bound on distinct people.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import gzip
import hashlib
import json
import math
import re
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from bs4 import BeautifulSoup

from sync_pqi_registry import ROOT, PQI_URL

KST = timezone(timedelta(hours=9))
PAGE_SIZE = 5000
PERIOD_YEAR = 2025
DETAIL_URL = "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId={}"


def parse_listing_page(content: bytes) -> tuple[int, int, list[dict]]:
    soup = BeautifulSoup(content.decode("utf-8"), "html.parser")
    info = soup.select_one(".board_info")
    if info is None:
        raise ValueError("PQI paging info missing")
    text = info.get_text(" ", strip=True)
    total_match = re.search(r"총\s*([\d,]+)\s*건", text)
    page_match = re.search(r"\(\s*\d+\s*/\s*([\d,]+)\s*페이지", text)
    if not total_match or not page_match:
        raise ValueError("PQI paging format changed")
    headers = [h.get_text(" ", strip=True) for h in soup.select("#qulListTb thead th")]
    if len(headers) != 8 or "취득자수" not in headers[7] or "2025" not in headers[7]:
        raise ValueError(f"PQI acquisition column changed: {headers!r}")
    rows = []
    for tr in soup.select("#qulListTb tbody tr"):
        cells = tr.find_all("td", recursive=False)
        if len(cells) != 8:
            raise ValueError("Unexpected PQI list row shape")
        registration = cells[0].get_text(" ", strip=True)
        if not re.fullmatch(r"\d{4}-\d{1,6}", registration):
            raise ValueError(f"Invalid registration number {registration!r}")
        classification = cells[1].get_text(" ", strip=True)
        if "폐지" in classification or "취소" in classification:
            raise ValueError("PQI list includes an ended qualification")
        acquired_text = cells[7].get_text(" ", strip=True)
        if acquired_text == "-":
            count = None
        elif re.fullmatch(r"[\d,]+", acquired_text):
            count = int(acquired_text.replace(",", ""))
        else:
            raise ValueError(f"Invalid acquisition count {acquired_text!r}")
        anchor = cells[2].select_one("a.qul_search_line")
        detail = re.fullmatch(r"javascript:detail\('(\d+)'\);?", anchor.get("href", "")) if anchor else None
        if not detail:
            raise ValueError(f"Missing PQI detail link for {registration}")
        rows.append({"registration_number": registration, "count_2025": count,
                     "pqi_detail_id": detail[1]})
    return (int(total_match[1].replace(",", "")),
            int(page_match[1].replace(",", "")), rows)


def collect_listing(*, pause_seconds: float = 0.2) -> dict:
    session = requests.Session()
    session.headers.update({"User-Agent": "Qualifications-catalog/1.0 (public PQI statistics)"})
    initial = session.get(PQI_URL, timeout=30)
    initial.raise_for_status()
    payload = {
        "recordCountPerPage": str(PAGE_SIZE), "pageIndex": "1",
        "searchQulCpCd": "0000", "searchMemSecCd": "0000",
        "searchQulRegYy": "0000", "searchOrderMethodRow": "qulRegNum DESC",
    }
    records = []
    hashes = []
    expected_total = expected_pages = None
    for page in range(1, 1000):
        payload["pageIndex"] = str(page)
        for attempt in range(3):
            try:
                response = session.post(PQI_URL, data=payload, timeout=120)
                response.raise_for_status()
                total, pages, page_records = parse_listing_page(response.content)
                break
            except (requests.RequestException, ValueError):
                if attempt == 2:
                    raise
                time.sleep(2 * (attempt + 1))
        if expected_total is None:
            expected_total, expected_pages = total, pages
            if total < 50_000 or pages != math.ceil(total / PAGE_SIZE):
                raise ValueError(f"Unexpected PQI count/paging: {total}, {pages}")
        if total != expected_total or pages != expected_pages:
            raise ValueError("PQI changed during collection")
        expected_rows = min(PAGE_SIZE, total - (page - 1) * PAGE_SIZE)
        if len(page_records) != expected_rows:
            raise ValueError(f"PQI page {page} has {len(page_records)}, expected {expected_rows}")
        records.extend(page_records)
        hashes.append({"page": page, "rows": len(page_records),
                       "sha256": hashlib.sha256(response.content).hexdigest()})
        print(f"PQI acquisitions page {page}/{pages}: {len(records)}/{total}", flush=True)
        if page == pages:
            break
        time.sleep(pause_seconds)
    registrations = [r["registration_number"] for r in records]
    if len(records) != expected_total or len(set(registrations)) != expected_total:
        raise ValueError("Duplicate/missing registrations in PQI snapshot")
    return {"source_url": PQI_URL,
            "retrieved_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
            "period_year": PERIOD_YEAR, "total": expected_total,
            "page_size": PAGE_SIZE, "page_hashes": hashes, "records": records}


def parse_detail(content: bytes, expected_registration: str) -> list[dict]:
    soup = BeautifulSoup(content.decode("utf-8"), "html.parser")
    registration = None
    for row in soup.select("table.gov_qul_info tr"):
        heading = row.find("th", string=lambda value: bool(value and value.strip() == "등록번호"))
        if heading:
            registration = heading.find_next_sibling("td").get_text(" ", strip=True)
            break
    if registration != expected_registration:
        raise ValueError(f"PQI detail registration mismatch: {registration!r} != {expected_registration!r}")
    table = soup.select_one("#grdStatTb")
    if table is None:
        raise ValueError("PQI grade statistics table missing")
    grades = []
    for row in table.select("tbody tr"):
        cells = row.find_all("td", recursive=False)
        if not cells or cells[0].get_text(" ", strip=True) != str(PERIOD_YEAR):
            continue
        if len(cells) != 7:
            raise ValueError("PQI grade statistics row changed")
        count_text = cells[5].get_text(" ", strip=True)
        if not re.fullmatch(r"[\d,]+", count_text):
            raise ValueError(f"Invalid PQI grade count: {count_text!r}")
        grades.append({"grade": cells[1].get_text(" ", strip=True),
                       "count": int(count_text.replace(",", ""))})
    return grades


def collect_detail(row: dict, snapshot_day: str) -> dict:
    detail_id = row["pqi_detail_id"]
    url = DETAIL_URL.format(detail_id)
    cache_dir = ROOT / "raw" / "pqi_acquisition_2025_detail_pages" / snapshot_day
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_file = cache_dir / f"{detail_id}.html.gz"
    if cache_file.exists():
        content = gzip.decompress(cache_file.read_bytes())
    else:
        for attempt in range(3):
            try:
                response = requests.get(url, timeout=30,
                                        headers={"User-Agent": "Qualifications-catalog/1.0 (public PQI statistics)"})
                response.raise_for_status()
                content = response.content
                break
            except requests.RequestException:
                if attempt == 2:
                    raise
                time.sleep(2 * (attempt + 1))
        temporary = cache_file.with_suffix(".part")
        temporary.write_bytes(gzip.compress(content, compresslevel=6))
        temporary.replace(cache_file)
    grades = parse_detail(content, row["registration_number"])
    grade_sum = sum(grade["count"] for grade in grades)
    return {"registration_number": row["registration_number"],
            "pqi_detail_id": detail_id, "detail_url": url,
            "list_count_2025": row["count_2025"],
            "detail_sha256": hashlib.sha256(content).hexdigest(),
            "grade_rows": grades,
            "grade_sum_2025": grade_sum,
            "grade_max_2025": max((grade["count"] for grade in grades), default=None),
            "list_matches_grade_sum": grade_sum == row["count_2025"]}


def verify_high(snapshot: dict) -> dict:
    candidates = [row for row in snapshot["records"]
                  if row["count_2025"] is not None and row["count_2025"] > 1000]
    snapshot_day = snapshot["retrieved_at_kst"][:10].replace("-", "")
    details = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        futures = {pool.submit(collect_detail, row, snapshot_day): row for row in candidates}
        for future in concurrent.futures.as_completed(futures):
            details.append(future.result())
            if len(details) % 20 == 0:
                print(f"PQI grade detail {len(details)}/{len(candidates)}", flush=True)
    details.sort(key=lambda row: row["registration_number"])
    return {"source_url": PQI_URL, "snapshot_at_kst": snapshot["retrieved_at_kst"],
            "period_year": PERIOD_YEAR,
            "count_meaning": "Issuer-reported acquisitions in 2025, not all-time distinct holders; PQI says reports can be incomplete/inaccurate",
            "high_list_total": len(candidates),
            "grade_sum_matches_list": sum(row["list_matches_grade_sum"] for row in details),
            "single_grade_over_1000_reported": sum(row["grade_max_2025"] is not None and row["grade_max_2025"] > 1000 for row in details),
            "details": details}


def apply_evidence(snapshot: dict, audit: dict, snapshot_path: Path) -> dict:
    source_id = f"pqi-acquisition-2025-{snapshot['retrieved_at_kst'][:10].replace('-', '')}"
    detail_by_registration = {row["registration_number"]: row for row in audit["details"]}
    reported = [row for row in snapshot["records"] if row["count_2025"] is not None]
    with sqlite3.connect(ROOT / "catalog.sqlite3", timeout=30) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        valid_private_ids = {row[0] for row in connection.execute(
            "SELECT id FROM qualification WHERE family='private' AND status='등록완료'"
        )}
        usable = [row for row in reported if "P:" + row["registration_number"] in valid_private_ids]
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
            """, (source_id, "민간자격정보서비스 2025년 취득자 수", "한국직업능력연구원",
                  PQI_URL, str(snapshot_path.relative_to(ROOT)).replace("\\", "/"),
                  snapshot["retrieved_at_kst"], str(PERIOD_YEAR),
                  hashlib.sha256(snapshot_path.read_bytes()).hexdigest(), len(reported)))
            connection.execute("""
                CREATE TABLE IF NOT EXISTS private_acquisition_evidence (
                    qualification_id TEXT PRIMARY KEY REFERENCES qualification(id),
                    period_year INTEGER NOT NULL,
                    annual_reported_count INTEGER NOT NULL CHECK(annual_reported_count>=0),
                    highest_grade_reported_count INTEGER,
                    detail_url TEXT,
                    grade_sum_matches_list INTEGER,
                    verdict TEXT NOT NULL CHECK(verdict IN
                        ('reported_annual_over_1000','current_total_unknown')),
                    source_id TEXT NOT NULL REFERENCES source_dataset(id),
                    grade_detail_json TEXT
                )
            """)
            connection.execute("DELETE FROM private_acquisition_evidence WHERE source_id=?", (source_id,))
            connection.executemany("""
                INSERT INTO private_acquisition_evidence
                (qualification_id,period_year,annual_reported_count,
                 highest_grade_reported_count,detail_url,grade_sum_matches_list,
                 verdict,source_id,grade_detail_json)
                VALUES (?,?,?,?,?,?,?,?,?)
            """, [(
                "P:" + row["registration_number"], PERIOD_YEAR, row["count_2025"],
                detail_by_registration[row["registration_number"]]["grade_max_2025"]
                if row["registration_number"] in detail_by_registration else None,
                detail_by_registration[row["registration_number"]]["detail_url"]
                if row["registration_number"] in detail_by_registration else None,
                int(detail_by_registration[row["registration_number"]]["list_matches_grade_sum"])
                if row["registration_number"] in detail_by_registration else None,
                "reported_annual_over_1000" if row["count_2025"] > 1000 else "current_total_unknown",
                source_id,
                json.dumps(detail_by_registration[row["registration_number"]], ensure_ascii=False)
                if row["registration_number"] in detail_by_registration else None,
            ) for row in usable])
    return {"source_id": source_id, "reported_rows": len(reported),
            "linked_current_private": len(usable), "not_linked_current": len(reported) - len(usable),
            "reported_annual_over_1000": sum(row["count_2025"] > 1000 for row in usable)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pause-seconds", type=float, default=0.2)
    parser.add_argument("--verify-high", action="store_true", help="Verify all >1,000 listing rows against grade details")
    parser.add_argument("--apply", action="store_true", help="Store reported counts with a non-exclusion verdict")
    args = parser.parse_args()
    existing = sorted((ROOT / "raw").glob(f"pqi_acquisition_{PERIOD_YEAR}_*.json"))
    if args.verify_high and existing:
        path = existing[-1]
        snapshot = json.loads(path.read_text(encoding="utf-8"))
    else:
        snapshot = collect_listing(pause_seconds=args.pause_seconds)
        path = ROOT / "raw" / f"pqi_acquisition_{PERIOD_YEAR}_{snapshot['retrieved_at_kst'][:10].replace('-', '')}.json"
        temporary = path.with_suffix(".json.part")
        temporary.write_text(json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        temporary.replace(path)
    counts = [row["count_2025"] for row in snapshot["records"]]
    print(json.dumps({"snapshot": str(path), "registrations": len(counts),
                      "reported_count": sum(value is not None for value in counts),
                      "list_count_over_1000_needs_grade_review": sum(value is not None and value > 1000 for value in counts)}))
    if args.verify_high:
        audit = verify_high(snapshot)
        audit_path = ROOT / "audit_pqi_acquisition_2025.json"
        audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({key: audit[key] for key in
                          ("high_list_total", "grade_sum_matches_list", "single_grade_over_1000_reported")}))
        if args.apply:
            print(json.dumps(apply_evidence(snapshot, audit, path)))
    elif args.apply:
        raise ValueError("--apply requires --verify-high")


if __name__ == "__main__":
    main()
