"""Stage exact-identity PQI detail fields for missing private-catalog values.

Archived official PQI pages are reused. With ``--fetch-missing-overviews`` this
also downloads only currently blank overview pages, pacing requests to PQI.
Collection writes a field-level evidence JSON; it never changes catalog.sqlite3.
Run ``--apply`` separately after reviewing the evidence.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import time
import zipfile
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup
from sync_pqi_registry import MISDIRECTED_WEBSITES


ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "catalog.sqlite3"
LINKS = ROOT / "pqi_detail_links.json"
RAW = ROOT / "raw"
ARCHIVES = sorted(RAW.glob("*pqi*details*.zip"))
STAGING = ROOT / "audit_pqi_detail_gap_enrichment.json"
LIVE_ARCHIVE = RAW / "pqi_missing_overviews_20261201.zip"
KST = timezone(timedelta(hours=9))
BASE_URL = "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId={}"


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def missing_rows(connection: sqlite3.Connection) -> dict[str, dict]:
    connection.row_factory = sqlite3.Row
    return {
        row["id"].removeprefix("P:"): dict(row)
        for row in connection.execute(
            """SELECT id,name,managing_body,source_id,overview,grade,ministry,job_duties
               FROM qualification WHERE family='private' AND status='등록완료'
               AND (NULLIF(TRIM(overview),'') IS NULL OR grade IS NULL
                    OR ministry IS NULL OR job_duties IS NULL)"""
        )
    }


def _basic_cell(table: BeautifulSoup, label: str) -> str:
    heading = table.find("th", string=lambda value: value and value.strip() == label)
    sibling = heading.find_next_sibling("td") if heading else None
    return sibling.get_text(" ", strip=True) if sibling else ""


def _basic_element(table: BeautifulSoup, label: str):
    heading = table.find("th", string=lambda value: value and value.strip() == label)
    return heading.find_next_sibling("td") if heading else None


def parse_detail(content: bytes, registration: str, name: str, issuer: str) -> dict:
    soup = BeautifulSoup(content.decode("utf-8"), "html.parser")
    basic = soup.select_one("table.gov_qul_info")
    if basic is None:
        raise ValueError("PQI detail basic-information table is missing")
    observed = (
        _basic_cell(basic, "등록번호"),
        _basic_cell(basic, "자격명").split(" (")[0].strip(),
        _basic_cell(basic, "자격발급기관").split(" (TEL")[0].strip(),
    )
    if observed != (registration, name, issuer):
        raise ValueError(f"PQI detail identity differs: {observed!r}")
    grades = []
    duties = []
    for table in soup.select("table.board_list"):
        caption = table.find("caption")
        if not caption or not caption.get_text(" ", strip=True).startswith("자격정보 "):
            continue
        heading = table.select_one("thead th")
        grade = heading.get_text(" ", strip=True) if heading else ""
        duty = _basic_cell(table, "직무내용")
        if not grade:
            continue
        if grade in grades:
            raise ValueError(f"Duplicate PQI grade {grade!r}")
        grades.append(grade)
        if duty:
            duties.append({"grade": grade, "content": duty})
    schedule_cell = _basic_element(basic, "검정시행일정")
    website = None
    homepage = soup.find("th", string=lambda value: value and value.strip() == "홈페이지")
    homepage_cell = homepage.find_next_sibling("td") if homepage else None
    homepage_anchor = homepage_cell.find("a") if homepage_cell else None
    if homepage_anchor:
        match = re.fullmatch(r"javascript:homePage\('([^']+)'\);?",
                             homepage_anchor.get("href", ""))
        if match:
            value = match.group(1).strip()
            if value and not value.startswith(("http://", "https://")):
                value = "https://" + value
            try:
                parsed_url = urlparse(value)
                hostname = parsed_url.hostname or ""
                labels = hostname.split(".")
                blocked = MISDIRECTED_WEBSITES.get(registration)
                if (parsed_url.scheme in {"http", "https"}
                        and len(labels) >= 2 and all(labels)
                        and not any(char.isspace() or ord(char) < 32 or ord(char) == 127
                                    for char in value)
                        and not parsed_url.username and not parsed_url.password
                        and (parsed_url.port is None or 0 < parsed_url.port <= 65535)
                        and (not blocked or hostname.lower().removeprefix("www.") != blocked)):
                    website = value
            except ValueError:
                # A malformed host/port is still valid detail evidence for
                # other fields, but never a website to publish.
                pass
    return {
        "registration_number": registration,
        "name": name,
        "managing_body": issuer,
        "ministry": _basic_cell(basic, "주무부처") or None,
        "grade": ",".join(grades) if grades else None,
        "job_duties": "\n".join(f"[{item['grade']}] {item['content']}" for item in duties) or None,
        "overview": "\n".join(f"[{item['grade']}] {item['content']}" for item in duties) or None,
        "website": website,
        "grade_duties": duties,
        "schedule_cell_text": schedule_cell.get_text(" ", strip=True) if schedule_cell else "",
        "schedule_pointers": [
            {"text": link.get_text(" ", strip=True), "href": link.get("href", "")}
            for link in schedule_cell.find_all("a")
        ] if schedule_cell else [],
    }


def _candidate(record: dict, content: bytes, archive: str, member: str,
               detail_id: str, archive_sha: str | None = None) -> dict:
    registration = record["id"].removeprefix("P:")
    parsed = parse_detail(content, registration, record["name"], record["managing_body"])
    fields = {
        field: parsed[field] for field in ("overview", "grade", "ministry", "job_duties")
        if not record.get(field) and parsed[field]
    }
    return {
        "qualification_id": record["id"],
        "name": record["name"],
        "managing_body": record["managing_body"],
        "source_id": record["source_id"],
        "official_detail_url": BASE_URL.format(detail_id),
        "pqi_detail_id": detail_id,
        "raw_archive": archive,
        "raw_member": member,
        "raw_sha256": digest(content),
        "archive_sha256": archive_sha,
        "fields": fields,
        "grade_duties": parsed["grade_duties"],
        "schedule_cell_text": parsed["schedule_cell_text"],
        "schedule_pointers": parsed["schedule_pointers"],
    }


def collect(connection: sqlite3.Connection, *, fetch_missing_overviews: bool = False,
            sleep_seconds: float = 0.25) -> dict:
    target = missing_rows(connection)
    links_doc = json.loads(LINKS.read_text(encoding="utf-8"))
    links = links_doc["by_qualification"]
    if not all(links.get("P:" + code, "").isdigit() for code in target):
        raise ValueError("A current PQI detail ID is missing")
    candidates = {}
    errors = []
    archive_hashes = {}
    archives = [*ARCHIVES, *([LIVE_ARCHIVE] if LIVE_ARCHIVE.exists() else [])]
    for archive in archives:
        archive_hashes[str(archive.relative_to(ROOT)).replace("\\", "/")] = digest(archive.read_bytes())
        with zipfile.ZipFile(archive) as zipped:
            for member in zipped.namelist():
                code = Path(member).stem
                if code not in target or code in candidates:
                    continue
                try:
                    record = target[code]
                    candidate = _candidate(
                        record, zipped.read(member),
                        str(archive.relative_to(ROOT)).replace("\\", "/"), member,
                        links[record["id"]], archive_hashes[str(archive.relative_to(ROOT)).replace("\\", "/")],
                    )
                    candidates[code] = candidate
                except Exception as error:
                    errors.append({"registration_number": code, "archive": archive.name,
                                   "error": str(error)})
    missing_overviews = [
        (code, record) for code, record in sorted(target.items())
        if not record.get("overview") and code not in candidates
    ]
    fetched = []
    if fetch_missing_overviews:
        if len(missing_overviews) > 100:
            raise ValueError("Refusing a broad PQI detail crawl")
        with requests.Session() as session, zipfile.ZipFile(
                LIVE_ARCHIVE, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zipped:
            session.headers.update({"User-Agent": "Qualifications-catalog/1.0 (targeted PQI detail verification)"})
            for code, record in missing_overviews:
                detail_id = links[record["id"]]
                url = BASE_URL.format(detail_id)
                try:
                    response = session.get(url, timeout=25)
                    response.raise_for_status()
                    if response.url != url:
                        raise ValueError(f"Unexpected PQI redirect: {response.url}")
                    content = response.content
                    candidate = _candidate(record, content,
                                           str(LIVE_ARCHIVE.relative_to(ROOT)).replace("\\", "/"),
                                           f"{code}.html", detail_id)
                    zipped.writestr(f"{code}.html", content)
                    candidates[code] = candidate
                    fetched.append(code)
                except Exception as error:
                    errors.append({"registration_number": code, "url": url,
                                   "error": str(error)})
                time.sleep(sleep_seconds)
    if fetched:
        archive_sha = digest(LIVE_ARCHIVE.read_bytes())
        archive_hashes[str(LIVE_ARCHIVE.relative_to(ROOT)).replace("\\", "/")] = archive_sha
        for code in fetched:
            candidates[code]["archive_sha256"] = archive_sha
    return {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "pqi_link_source_id": links_doc["source_id"],
        "pqi_link_snapshot_sha256": links_doc["snapshot_sha256"],
        "archives": archive_hashes,
        "target_qualifications": len(target),
        "missing_overview_target": sum(not row.get("overview") for row in target.values()),
        "live_overview_requests": len(missing_overviews) if fetch_missing_overviews else 0,
        "identity_verified_pages": len(candidates),
        "fields_staged": {field: sum(field in row["fields"] for row in candidates.values())
                          for field in ("overview", "grade", "ministry", "job_duties")},
        "entries": [candidates[code] for code in sorted(candidates)],
        "errors": errors,
        "interpretation": "PQI detail fields are official but may omit schedules. The schedule cell is retained for review, never promoted to an exam date without a dated credential-specific notice.",
    }


def prefetch_missing_overviews_from_snapshot(sleep_seconds: float = 0.25) -> dict:
    """Fetch <=100 blank-overview pages without needing a DB read lock."""
    snapshots = sorted(RAW.glob("pqi_current_*.json"))
    if not snapshots:
        raise ValueError("Current PQI search-list snapshot is missing")
    snapshot = json.loads(snapshots[-1].read_text(encoding="utf-8"))
    rows = [record for record in snapshot["records"] if not record.get("overview")]
    if len(rows) > 100:
        raise ValueError("Refusing a broad PQI detail crawl")
    cached_codes = set()
    for archive in ARCHIVES:
        with zipfile.ZipFile(archive) as zipped:
            cached_codes.update(Path(member).stem for member in zipped.namelist())
    targets = [row for row in rows if row["registration_number"] not in cached_codes]
    errors = []
    saved = 0
    with requests.Session() as session, zipfile.ZipFile(
            LIVE_ARCHIVE, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zipped:
        session.headers.update({"User-Agent": "Qualifications-catalog/1.0 (targeted PQI detail verification)"})
        for record in targets:
            code = record["registration_number"]
            detail_id = str(record["pqi_detail_id"])
            if not detail_id.isdigit():
                errors.append({"registration_number": code, "error": "Missing PQI detail ID"})
                continue
            url = BASE_URL.format(detail_id)
            try:
                response = session.get(url, timeout=25)
                response.raise_for_status()
                if response.url != url:
                    raise ValueError(f"Unexpected PQI redirect: {response.url}")
                parse_detail(response.content, code, record["name"], record["managing_body"])
                zipped.writestr(f"{code}.html", response.content)
                saved += 1
            except Exception as error:
                errors.append({"registration_number": code, "url": url, "error": str(error)})
            time.sleep(sleep_seconds)
    return {"snapshot": str(snapshots[-1].relative_to(ROOT)), "target": len(targets),
            "saved": saved, "errors": errors, "archive": str(LIVE_ARCHIVE.relative_to(ROOT)),
            "archive_sha256": digest(LIVE_ARCHIVE.read_bytes())}


def apply_verified(connection: sqlite3.Connection, staging: dict) -> dict:
    """Fill blank fields only, keeping field-level official source evidence."""
    connection.row_factory = sqlite3.Row
    if staging["pqi_link_source_id"] != connection.execute(
            "SELECT id FROM source_dataset WHERE id LIKE 'pqi_current_%' "
            "ORDER BY retrieved_at_kst DESC LIMIT 1").fetchone()[0]:
        raise ValueError("PQI registration snapshot changed since collection")
    for path, expected in staging["archives"].items():
        archive = (ROOT / path).resolve()
        if not archive.is_relative_to(ROOT) or digest(archive.read_bytes()) != expected:
            raise ValueError(f"PQI detail archive changed: {path}")
    applied = {field: 0 for field in ("overview", "grade", "ministry", "job_duties")}
    with connection:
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
        for entry in staging["entries"]:
            row = connection.execute(
                "SELECT id,name,managing_body,source_id,overview,grade,ministry,job_duties "
                "FROM qualification WHERE id=? AND family='private' AND status='등록완료'",
                (entry["qualification_id"],),
            ).fetchone()
            if row is None or any(row[key] != entry[key] for key in ("name", "managing_body", "source_id")):
                raise ValueError(f"PQI identity changed: {entry['qualification_id']}")
            archive_path = ROOT / entry["raw_archive"]
            with zipfile.ZipFile(archive_path) as zipped:
                raw = zipped.read(entry["raw_member"])
            if digest(raw) != entry["raw_sha256"]:
                raise ValueError(f"PQI detail page changed: {entry['qualification_id']}")
            parsed = parse_detail(raw, row["id"].removeprefix("P:"), row["name"], row["managing_body"])
            for field, value in entry["fields"].items():
                if field not in applied or parsed[field] != value:
                    raise ValueError(f"PQI field evidence mismatch: {entry['qualification_id']}:{field}")
                if row[field]:
                    continue
                connection.execute(f"UPDATE qualification SET {field}=? WHERE id=?",
                                   (value, entry["qualification_id"]))
                connection.execute("""INSERT INTO qualification_field_evidence VALUES(?,?,?,?,?,?,?)
                    ON CONFLICT(qualification_id,field_name) DO UPDATE SET
                    official_detail_url=excluded.official_detail_url,
                    raw_archive=excluded.raw_archive,raw_member=excluded.raw_member,
                    raw_sha256=excluded.raw_sha256,checked_at_kst=excluded.checked_at_kst""",
                    (entry["qualification_id"], field, entry["official_detail_url"],
                     entry["raw_archive"], entry["raw_member"], entry["raw_sha256"],
                     staging["checked_at_kst"]),
                )
                applied[field] += 1
        if connection.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("PQI field evidence has broken foreign keys")
    return applied


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DATABASE)
    parser.add_argument("--fetch-missing-overviews", action="store_true")
    parser.add_argument("--prefetch-from-current-snapshot", action="store_true")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--sleep-seconds", type=float, default=0.25)
    args = parser.parse_args()
    if args.prefetch_from_current_snapshot:
        print(json.dumps(prefetch_missing_overviews_from_snapshot(args.sleep_seconds),
                         ensure_ascii=False))
        return
    if args.apply:
        staging = json.loads(STAGING.read_text(encoding="utf-8"))
        with closing(sqlite3.connect(args.database, timeout=60)) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            print(json.dumps({"applied": apply_verified(connection, staging)}, ensure_ascii=False))
        return
    with closing(sqlite3.connect(args.database)) as connection:
        staging = collect(connection, fetch_missing_overviews=args.fetch_missing_overviews,
                          sleep_seconds=args.sleep_seconds)
    STAGING.write_text(json.dumps(staging, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: staging[key] for key in
                      ("target_qualifications", "missing_overview_target",
                       "live_overview_requests", "identity_verified_pages", "fields_staged")},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
