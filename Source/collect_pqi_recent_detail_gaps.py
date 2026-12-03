"""Resume a paced PQI detail collection for newer private registrations.

The current official PQI list supplies registration identities but omits
grade, ministry and grade-specific duty fields for registrations added after
the half-year public file. Save one gzipped, identity-checked official page per
registration as a checkpoint. Run ``--apply`` only after reviewing the audit;
it fills blank fields in short transactions and records page hashes/URLs.
The PQI detail page does not publish a registration date or a reliable future
exam date, so neither is inferred here.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import gzip
import hashlib
import json
import sqlite3
import threading
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

from enrich_pqi_detail_gaps import BASE_URL, ROOT, digest, parse_detail


DATABASE = ROOT / "catalog.sqlite3"
DETAIL_LINKS = ROOT / "pqi_detail_links.json"
CACHE_DIR = ROOT / "raw" / "pqi_recent_detail_pages_20261201"
AUDIT = ROOT / "audit_pqi_recent_detail_gaps.json"
PAGE_AUDIT = ROOT / "audit_pqi_recent_detail_pages_20261201.json"
KST = timezone(timedelta(hours=9))
FIELD_NAMES = ("overview", "grade", "ministry", "job_duties", "website")
_THREAD = threading.local()


def current_targets(connection: sqlite3.Connection) -> tuple[str, dict[str, dict]]:
    connection.row_factory = sqlite3.Row
    source = connection.execute(
        "SELECT id FROM source_dataset WHERE id LIKE 'pqi_current_%' "
        "ORDER BY retrieved_at_kst DESC LIMIT 1"
    ).fetchone()
    if source is None:
        raise ValueError("Current PQI source is missing")
    rows = {
        row["id"].removeprefix("P:"): dict(row)
        for row in connection.execute(
            """SELECT id,name,managing_body,source_id,overview,grade,ministry,job_duties,website
               FROM qualification WHERE family='private' AND status='등록완료'
               AND (NULLIF(TRIM(grade),'') IS NULL OR
                    NULLIF(TRIM(ministry),'') IS NULL OR
                    NULLIF(TRIM(job_duties),'') IS NULL)"""
        )
    }
    return source["id"], rows


def cache_path(registration: str) -> Path:
    if not len(registration) <= 12 or not all(c.isdigit() or c == "-" for c in registration):
        raise ValueError("Invalid PQI registration number")
    return CACHE_DIR / f"{registration}.html.gz"


def read_cache(registration: str, record: dict, *, verify: bool = True) -> bytes | None:
    path = cache_path(registration)
    if not path.exists():
        return None
    raw = gzip.decompress(path.read_bytes())
    if verify:
        parse_detail(raw, registration, record["name"], record["managing_body"])
    return raw


class RateLimiter:
    def __init__(self, seconds: float):
        self.seconds = seconds
        self.next_at = 0.0
        self.lock = threading.Lock()

    def wait(self) -> None:
        with self.lock:
            now = time.monotonic()
            delay = max(0.0, self.next_at - now)
            self.next_at = max(now, self.next_at) + self.seconds
        if delay:
            time.sleep(delay)


def _session() -> requests.Session:
    session = getattr(_THREAD, "session", None)
    if session is None:
        session = requests.Session()
        session.headers.update({
            "User-Agent": "Qualifications-catalog/1.0 (official PQI detail verification)"
        })
        _THREAD.session = session
    return session


def fetch_one(code: str, record: dict, detail_id: str,
              limiter: RateLimiter) -> dict:
    path = cache_path(code)
    try:
        cached = read_cache(code, record)
        if cached is not None:
            return {"registration_number": code, "status": "cached",
                    "raw_sha256": digest(cached)}
    except Exception:
        # A corrupt or stale checkpoint is replaced only after a verified fetch.
        pass
    url = BASE_URL.format(detail_id)
    errors = []
    for attempt in range(3):
        limiter.wait()
        try:
            response = _session().get(url, timeout=25)
            response.raise_for_status()
            if response.url != url:
                raise ValueError(f"Unexpected PQI redirect: {response.url}")
            raw = response.content
            parsed = parse_detail(raw, code, record["name"], record["managing_body"])
            temporary = path.with_suffix(".part")
            temporary.write_bytes(gzip.compress(raw, compresslevel=6))
            temporary.replace(path)
            return {"registration_number": code, "status": "fetched",
                    "raw_sha256": digest(raw), "grade": parsed["grade"],
                    "ministry": parsed["ministry"], "duties": bool(parsed["job_duties"]),
                    "website": parsed["website"]}
        except Exception as error:
            errors.append(f"{type(error).__name__}: {error}")
            if attempt < 2:
                time.sleep(1.5 * (attempt + 1))
    return {"registration_number": code, "status": "failed", "url": url,
            "errors": errors}


def collect(*, workers: int = 4, min_interval: float = 0.3,
            limit: int | None = None) -> dict:
    with closing(sqlite3.connect(DATABASE, timeout=30)) as connection:
        source_id, rows = current_targets(connection)
    links = json.loads(DETAIL_LINKS.read_text(encoding="utf-8"))
    if links["source_id"] != source_id:
        raise ValueError("PQI detail IDs were built from a different current snapshot")
    by_id = links["by_qualification"]
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    items = sorted(rows.items())
    if limit is not None:
        items = items[:limit]
    for code, record in items:
        if not str(by_id.get(record["id"], "")).isdigit():
            raise ValueError(f"Missing PQI detail ID: {code}")
    limiter = RateLimiter(min_interval)
    results = []
    print(f"PQI detail target {len(items)}; workers={workers}, min_interval={min_interval}s", flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(fetch_one, code, record, by_id[record["id"]], limiter): code
            for code, record in items
        }
        for future in concurrent.futures.as_completed(futures):
            results.append(future.result())
            if len(results) % 100 == 0 or len(results) == len(items):
                print(f"PQI detail {len(results)}/{len(items)}; "
                      f"verified={sum(r['status'] != 'failed' for r in results)}; "
                      f"failed={sum(r['status'] == 'failed' for r in results)}", flush=True)
    summary = {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "source_id": source_id,
        "snapshot_sha256": links["snapshot_sha256"],
        "target_count": len(items),
        "verified": sum(r["status"] != "failed" for r in results),
        "fetched": sum(r["status"] == "fetched" for r in results),
        "cached": sum(r["status"] == "cached" for r in results),
        "failed": [r for r in results if r["status"] == "failed"],
        "cache_dir": str(CACHE_DIR.relative_to(ROOT)).replace("\\", "/"),
        "meaning": "Official PQI detail pages supply grade/ministry/duties; exact exam dates and registration date are not inferred.",
    }
    AUDIT.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def apply_cached(*, batch_size: int = 100) -> dict:
    summary = json.loads(AUDIT.read_text(encoding="utf-8"))
    page_audit = json.loads(PAGE_AUDIT.read_text(encoding="utf-8"))
    if page_audit["source_id"] != summary["source_id"]:
        raise ValueError("PQI detail page audit uses a different current snapshot")
    audited_hashes = page_audit["raw_sha256_by_registration"]
    detail_links = json.loads(DETAIL_LINKS.read_text(encoding="utf-8"))["by_qualification"]
    with closing(sqlite3.connect(DATABASE, timeout=60)) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        source_id, rows = current_targets(connection)
        if source_id != summary["source_id"]:
            raise ValueError("PQI current snapshot changed after collection")
        applied = {field: 0 for field in FIELD_NAMES}
        skipped = []
        files = sorted(CACHE_DIR.glob("*.html.gz"))
        connection.execute("""CREATE TABLE IF NOT EXISTS qualification_field_evidence (
            qualification_id TEXT NOT NULL REFERENCES qualification(id),
            field_name TEXT NOT NULL,
            official_detail_url TEXT NOT NULL,
            raw_archive TEXT NOT NULL,
            raw_member TEXT NOT NULL,
            raw_sha256 TEXT NOT NULL,
            checked_at_kst TEXT NOT NULL,
            PRIMARY KEY(qualification_id,field_name)
        )""")
        for offset in range(0, len(files), batch_size):
            with connection:
                for path in files[offset:offset + batch_size]:
                    code = path.name.removesuffix(".html.gz")
                    record = rows.get(code)
                    if record is None:
                        continue
                    if code not in audited_hashes:
                        skipped.append({"registration_number": code,
                                        "error": "Page missing from verified detail audit"})
                        continue
                    savepoint_open = False
                    try:
                        raw = read_cache(code, record, verify=False)
                        if raw is None:
                            continue
                        if digest(raw) != audited_hashes[code]:
                            raise ValueError("PQI detail page changed since verified audit")
                        parsed = parse_detail(raw, code, record["name"], record["managing_body"])
                        connection.execute("SAVEPOINT pqi_detail_record")
                        savepoint_open = True
                        changed_fields = []
                        for field in FIELD_NAMES:
                            value = parsed[field]
                            if (record.get(field) and str(record[field]).strip()) or not value:
                                continue
                            updated = connection.execute(
                                f"UPDATE qualification SET {field}=? WHERE id=? "
                                f"AND name=? AND managing_body=? AND source_id=? "
                                f"AND NULLIF(TRIM({field}),'') IS NULL",
                                (value, record["id"], record["name"],
                                 record["managing_body"], record["source_id"]),
                            )
                            if updated.rowcount != 1:
                                skipped.append({"registration_number": code,
                                                "error": f"Identity or {field} changed before update"})
                                continue
                            connection.execute("""INSERT INTO qualification_field_evidence
                                (qualification_id,field_name,official_detail_url,raw_archive,
                                 raw_member,raw_sha256,checked_at_kst)
                                VALUES(?,?,?,?,?,?,?)
                                ON CONFLICT(qualification_id,field_name) DO UPDATE SET
                                official_detail_url=excluded.official_detail_url,
                                raw_archive=excluded.raw_archive,raw_member=excluded.raw_member,
                                raw_sha256=excluded.raw_sha256,checked_at_kst=excluded.checked_at_kst""",
                                (record["id"], field, BASE_URL.format(detail_links[record["id"]]),
                                 str(path.relative_to(ROOT)).replace("\\", "/"), "",
                                 digest(raw), summary["checked_at_kst"]),
                            )
                            changed_fields.append(field)
                        connection.execute("RELEASE SAVEPOINT pqi_detail_record")
                        savepoint_open = False
                        for field in changed_fields:
                            applied[field] += 1
                    except Exception as error:
                        if savepoint_open:
                            connection.execute("ROLLBACK TO SAVEPOINT pqi_detail_record")
                            connection.execute("RELEASE SAVEPOINT pqi_detail_record")
                        skipped.append({"registration_number": code, "error": str(error)})
                if connection.execute("PRAGMA foreign_key_check").fetchone():
                    raise ValueError("PQI detail evidence has broken foreign keys")
            print(f"PQI fields applied from {min(offset + batch_size, len(files))}/{len(files)} pages", flush=True)
    result = {"applied": applied, "skipped": skipped, "cache_files": len(files)}
    summary["apply_result"] = result
    summary["applied_at_kst"] = datetime.now(KST).isoformat(timespec="seconds")
    AUDIT.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--min-interval", type=float, default=0.3)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.workers < 1 or args.workers > 6 or args.min_interval < 0.25:
        parser.error("workers must be 1..6 and min-interval at least 0.25 seconds")
    if args.apply:
        print(json.dumps(apply_cached(), ensure_ascii=False), flush=True)
    else:
        result = collect(workers=args.workers, min_interval=args.min_interval,
                         limit=args.limit)
        print(json.dumps({key: result[key] for key in ("target_count", "verified", "fetched", "cached")},
                         ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
