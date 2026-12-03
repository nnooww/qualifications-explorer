"""Reconcile private qualifications with PQI's current public search list.

The half-year data.go.kr CSV has richer fields, but can be stale between
releases. PQI's public search list is the authoritative current-registration
check. A missing row is hidden as unverified, not labelled abolished.

Run ``python sync_pqi_registry.py --apply``. The complete extracted listing,
page hashes, and a database backup are retained locally before the update.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "catalog.sqlite3"
PQI_URL = "https://www.pqi.or.kr/inf/qul/infQulList.do"
KST = timezone(timedelta(hours=9))
MISDIRECTED_WEBSITES = {
    # PQI's old golf-caddie association links now open an unrelated academy.
    "2016-003613": "kgca.co.kr",
    "2016-003614": "kgca.co.kr",
    "2015-004790": "kgca.co.kr",
}
UNASSIGNED_TEST_DETAIL_ID = "135597"


def parse_website(anchor, registration_number: str) -> str | None:
    if not anchor:
        return None
    href = anchor.get("href", "")
    match = re.fullmatch(r"javascript:linkHome\('([^']+)'\);?", href)
    if not match:
        return None
    value = match.group(1).strip()
    if not value:
        return None
    if not value.startswith(("http://", "https://")):
        value = "https://" + value
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return None
    blocked_host = MISDIRECTED_WEBSITES.get(registration_number)
    if blocked_host and parsed.hostname.lower().removeprefix("www.") == blocked_host:
        return None
    return value


def parse_page(content: bytes, *, excluded_unregistered: list[dict] | None = None
               ) -> tuple[int, int, list[dict]]:
    soup = BeautifulSoup(content.decode("utf-8"), "html.parser")
    board_info = soup.select_one(".board_info")
    if board_info is None:
        raise ValueError("PQI search count is missing")
    info = board_info.get_text(" ", strip=True)
    count_match = re.search(r"총\s*([\d,]+)\s*건", info)
    page_match = re.search(r"\(\s*\d+\s*/\s*([\d,]+)\s*페이지", info)
    if not count_match or not page_match:
        raise ValueError(f"Could not parse PQI paging: {info[:120]}")
    total = int(count_match.group(1).replace(",", ""))
    page_count = int(page_match.group(1).replace(",", ""))
    records = []
    for row in soup.select("#qulListTb tbody tr"):
        cells = row.find_all("td", recursive=False)
        if len(cells) < 5:
            raise ValueError("Unexpected PQI search row")
        registration = cells[0].get_text(" ", strip=True)
        classification = cells[1].get_text(" ", strip=True)
        title = cells[2].select_one(".qul_search_text")
        institution = cells[3].select_one(".qul_org_text")
        name = title.get_text(" ", strip=True) if title else ""
        body = institution.get_text(" ", strip=True) if institution else ""
        link = cells[2].select_one("a.qul_search_line")
        detail_match = re.fullmatch(r"javascript:detail\('(\d+)'\);?", link.get("href", "")) if link else None
        if (registration == "미부여" and name == "행공테스트2공동ㅇ"
                and detail_match and detail_match.group(1) == UNASSIGNED_TEST_DETAIL_ID
                and excluded_unregistered is not None):
            excluded_unregistered.append({
                "registration_number": registration, "name": name,
                "classification": classification,
                "managing_body": body, "pqi_detail_id": detail_match.group(1),
                "reason": "PQI list row has no registration number; not a registered qualification",
            })
            continue
        if not re.fullmatch(r"\d{4}-\d{1,6}", registration) or not name:
            raise ValueError(f"Incomplete PQI row: {registration!r}, {name!r}, {body!r}")
        if not classification or "폐지" in classification or "취소" in classification:
            raise ValueError(f"Unexpected PQI classification: {classification!r}")
        records.append({
            "registration_number": registration,
            "classification": classification,
            "name": name,
            "managing_body": body or None,
            "website": parse_website(cells[3].select_one("a.qul_search_home"), registration),
            "overview": cells[2].get("title") or None,
            "pqi_detail_id": detail_match.group(1) if detail_match else None,
        })
    return total, page_count, records


def collect(page_size: int, pause_seconds: float) -> dict:
    session = requests.Session()
    session.headers.update({"User-Agent": "Qualifications-catalog/1.0 (public PQI registry reconciliation)"})
    initial = session.get(PQI_URL, timeout=30)
    initial.raise_for_status()
    payload = {
        "recordCountPerPage": str(page_size),
        "pageIndex": "1",
        "searchQulCpCd": "0000",
        "searchMemSecCd": "0000",
        "searchQulRegYy": "0000",
        "searchOrderMethodRow": "qulRegNum DESC",
    }
    records: list[dict] = []
    excluded_unregistered: list[dict] = []
    page_hashes: list[dict] = []
    cache_dir = ROOT / "tmp" / "pqi_pages" / datetime.now(KST).strftime("%Y%m%d")
    cache_dir.mkdir(parents=True, exist_ok=True)
    expected_total: int | None = None
    expected_pages: int | None = None
    for page in range(1, 10_000):
        payload["pageIndex"] = str(page)
        cache_file = cache_dir / f"page_{page:04d}_{page_size}.json"
        cached = None
        if page > 1 and cache_file.exists() and time.time() - cache_file.stat().st_mtime < 1800:
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            if expected_total is not None and cached["total"] != expected_total:
                cached = None
        if cached:
            total, pages, page_records = cached["total"], cached["pages"], cached["records"]
            excluded_on_page = cached.get("excluded_unregistered", [])
            response_hash = cached["sha256"]
        else:
            for attempt in range(3):
                excluded_on_page = []
                try:
                    response = session.post(PQI_URL, data=payload, timeout=120)
                    response.raise_for_status()
                    total, pages, page_records = parse_page(
                        response.content, excluded_unregistered=excluded_on_page
                    )
                    break
                except (requests.RequestException, ValueError):
                    if attempt == 2:
                        raise
                    time.sleep(2 * (attempt + 1))
            response_hash = hashlib.sha256(response.content).hexdigest()
            cache_file.write_text(json.dumps({
                "total": total, "pages": pages, "records": page_records,
                "excluded_unregistered": excluded_on_page,
                "sha256": response_hash,
            }, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        if expected_total is None:
            expected_total, expected_pages = total, pages
            if total < 50_000 or pages != math.ceil(total / page_size):
                raise ValueError(f"Unexpected PQI total/paging: {total}, {pages}")
        if total != expected_total or pages != expected_pages:
            raise ValueError("PQI registry changed during collection; retry the snapshot")
        expected_on_page = min(page_size, total - (page - 1) * page_size)
        if len(page_records) + len(excluded_on_page) != expected_on_page:
            raise ValueError(f"PQI page {page} has {len(page_records)} registered rows and "
                             f"{len(excluded_on_page)} unassigned rows; expected {expected_on_page}")
        records.extend(page_records)
        excluded_unregistered.extend({**row, "page": page} for row in excluded_on_page)
        page_hashes.append({"page": page, "rows": len(page_records), "sha256": response_hash})
        print(f"PQI page {page}/{pages}: {len(records)}/{total}", flush=True)
        if page == pages:
            break
        time.sleep(pause_seconds)
    registrations = [row["registration_number"] for row in records]
    if (len(records) + len(excluded_unregistered) != expected_total
            or len(set(registrations)) != len(records)):
        raise ValueError("PQI snapshot has missing or duplicate registration numbers")
    return {
        "source_url": PQI_URL,
        "retrieved_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "total": len(records),
        "reported_total": expected_total,
        "excluded_unregistered": excluded_unregistered,
        "page_size": page_size,
        "page_hashes": page_hashes,
        "records": records,
    }


def write_snapshot(snapshot: dict) -> Path:
    day = snapshot["retrieved_at_kst"][:10].replace("-", "")
    path = ROOT / "raw" / f"pqi_current_{day}.json"
    path.parent.mkdir(exist_ok=True)
    temporary = path.with_suffix(".json.part")
    temporary.write_text(json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    temporary.replace(path)
    return path


def apply_snapshot(snapshot: dict, raw_path: Path) -> dict:
    source_id = "pqi_current_" + snapshot["retrieved_at_kst"][:10].replace("-", "")
    day = snapshot["retrieved_at_kst"][:10].replace("-", "")
    backup_path = ROOT / "tmp" / f"catalog_before_pqi_{day}.sqlite3"
    backup_path.parent.mkdir(exist_ok=True)
    connection = sqlite3.connect(DATABASE)
    connection.execute("PRAGMA foreign_keys = ON")
    if not backup_path.exists():
        backup = sqlite3.connect(backup_path)
        try:
            connection.backup(backup)
        finally:
            backup.close()
    before = dict(connection.execute(
        "SELECT id, name FROM qualification WHERE family='private' AND status='등록완료'"
    ))
    current_ids = {"P:" + row["registration_number"] for row in snapshot["records"]}
    new_count = len(current_ids - before.keys())
    hidden_count = len(before.keys() - current_ids)
    raw_hash = hashlib.sha256(raw_path.read_bytes()).hexdigest()
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("""
            INSERT INTO source_dataset
            (id,title,provider,source_url,raw_path,retrieved_at_kst,source_modified_at,sha256,raw_row_count)
            VALUES (?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET
                title=excluded.title, provider=excluded.provider,
                source_url=excluded.source_url, raw_path=excluded.raw_path,
                retrieved_at_kst=excluded.retrieved_at_kst,
                sha256=excluded.sha256, raw_row_count=excluded.raw_row_count
        """, (
            source_id,
            "민간자격 등록정보",
            "한국직업능력연구원",
            PQI_URL,
            str(raw_path.relative_to(ROOT)).replace("\\", "/"),
            snapshot["retrieved_at_kst"], None, raw_hash, snapshot["total"],
        ))
        connection.execute("CREATE TEMP TABLE pqi_current_ids(id TEXT PRIMARY KEY)")
        connection.executemany(
            "INSERT INTO pqi_current_ids(id) VALUES (?)",
            ((identifier,) for identifier in current_ids),
        )
        connection.execute("""
            UPDATE qualification SET status='현재 등록 목록에 없음'
            WHERE family='private' AND status='등록완료'
              AND NOT EXISTS (SELECT 1 FROM pqi_current_ids p WHERE p.id=qualification.id)
        """)
        existing_ids = {row[0] for row in connection.execute(
            "SELECT id FROM qualification WHERE family='private'"
        )}
        update_rows = []
        insert_rows = []
        for line, row in enumerate(snapshot["records"], start=1):
            identifier = "P:" + row["registration_number"]
            if identifier in existing_ids:
                update_rows.append((
                    row["name"], row["managing_body"], row["name"], row["managing_body"],
                    row["website"], row["website"], row["name"], row["managing_body"],
                    row["overview"], row["overview"],
                    source_id, line, identifier,
                ))
            else:
                insert_rows.append((
                    identifier, "private", row["name"], None, row["managing_body"], None,
                    "등록완료", row["registration_number"], None, None, None,
                    row["classification"] if "공인" in row["classification"] else None,
                    None, row["overview"], None, row["website"], None,
                    source_id, line,
                ))
        # The current list can omit fields present on a verified detail page.
        # Retain them only while both the qualification and issuer identities match.
        connection.executemany("""
            UPDATE qualification SET name=?, managing_body=?,
                website=CASE WHEN name=? AND managing_body IS ?
                    THEN COALESCE(NULLIF(?, ''), website) ELSE ? END,
                overview=CASE WHEN name=? AND managing_body IS ?
                    THEN COALESCE(NULLIF(?, ''), overview) ELSE ? END,
                status='등록완료', source_id=?, source_row=? WHERE id=?
        """, update_rows)
        connection.executemany("""
            INSERT INTO qualification
            (id,family,name,grade,managing_body,ministry,status,registration_number,
             registered_on,withdrawn_on,cancelled_on,accredited,grade_accredited,
             overview,job_duties,website,related_law,source_id,source_row)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, insert_rows)
        active = connection.execute(
            "SELECT COUNT(*) FROM qualification WHERE family='private' AND status='등록완료'"
        ).fetchone()[0]
        if active != snapshot["total"]:
            raise ValueError(f"Active private count {active} != PQI count {snapshot['total']}")
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
    return {"active": snapshot["total"], "new": new_count, "hidden": hidden_count, "backup": str(backup_path)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="update catalog.sqlite3 after validated collection")
    parser.add_argument("--page-size", type=int, default=5000)
    parser.add_argument("--pause", type=float, default=0.4)
    args = parser.parse_args()
    if not 1 <= args.page_size <= 5000 or args.pause < 0:
        parser.error("page size must be 1..5000 and pause nonnegative")
    snapshot = collect(args.page_size, args.pause)
    path = write_snapshot(snapshot)
    print(f"Saved verified PQI snapshot: {path}", flush=True)
    if args.apply:
        print("Database reconciliation:", json.dumps(apply_snapshot(snapshot, path), ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
