"""Recheck public pages used in the high-acquisition private qualification audit.

This archives public responses and does not infer an exam date from a page's
HTTP status, a course date, or an unrelated year printed on the page.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
PRIORITY = ROOT / "audit_private_high_annual_recheck_20261125.json"
NILE = ROOT / "audit_nile_24_highannual_20261125.json"
HOSPITAL = ROOT / "audit_hospitalcoordinator_10_highannual_20261125.json"
OUTPUT = ROOT / "audit_private_high_annual_sources_20261128.json"
RAW = ROOT / "raw" / "private_high_annual_sources_20261128"
KST = timezone(timedelta(hours=9))
HEADERS = {"User-Agent": "Qualifications-catalog/1.0 (official public source verification)"}


def sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def fetch(url: str) -> dict:
    name = sha256(url.encode("utf-8"))[:20] + ".html"
    try:
        response = requests.get(url, headers=HEADERS, timeout=20)
        content = response.content
        if len(content) > 5_000_000:
            return {"url": url, "status": response.status_code, "error": "response_too_large"}
        response.encoding = response.apparent_encoding
        text = BeautifulSoup(response.text, "html.parser").get_text(" ", strip=True)
        result = {
            "url": url,
            "status": response.status_code,
            "final_url": response.url,
            "content_type": response.headers.get("Content-Type"),
            "bytes": len(content),
            "sha256": sha256(content),
            "visible_2027_count": len(re.findall(r"2027", text)),
            "visible_2026_count": len(re.findall(r"2026", text)),
            "visible_text_excerpt": text[:300],
            "raw_path": None,
        }
        if response.ok:
            RAW.mkdir(parents=True, exist_ok=True)
            path = RAW / name
            path.write_bytes(content)
            result["raw_path"] = str(path.relative_to(ROOT)).replace("\\", "/")
        return result
    except requests.RequestException as exc:
        return {"url": url, "status": None, "error": type(exc).__name__}


def main() -> None:
    priority = json.loads(PRIORITY.read_text(encoding="utf-8"))
    nile = json.loads(NILE.read_text(encoding="utf-8"))
    hospital = json.loads(HOSPITAL.read_text(encoding="utf-8"))
    if priority["counts"]["annual_priority_qualifications"] != 151:
        raise ValueError("Priority roster changed")
    nile_ids = {item["qualification_id"] for item in nile["items"]}
    hospital_items = {item["qualification_id"]: item for item in hospital["items"]}
    selected = [item for item in priority["items"] if not item["has_saved_future_exam"]]
    if len(selected) != 99 or len(nile_ids) != 24 or len(hospital_items) != 10:
        raise ValueError("Prior audited qualification count changed")
    with sqlite3.connect(ROOT / "catalog.sqlite3") as connection:
        current = dict((row[0], row[1:]) for row in connection.execute(
            "SELECT id,name,managing_body,status FROM qualification WHERE family='private'"
        ))
    items = []
    for item in selected:
        identifier = item["qualification_id"]
        if current.get(identifier) != (
            item["qualification_name"], item["issuer"], "등록완료"
        ):
            raise ValueError(f"Current PQI identity mismatch: {identifier}")
        url = item["initial_checked_source_url"]
        if identifier in nile_ids:
            url = nile["official_catalog_url"]
        if identifier in hospital_items:
            info = hospital_items[identifier]
            url = info.get("provider_course_url") or info.get("checked_catalog_url")
        if identifier in {"P:2014-1112", "P:2011-0771"}:
            # The data.go.kr file update date is not an exam date. Link the
            # issuer's actual schedule instead of the dataset metadata.
            url = "https://www.dataq.or.kr/www/accept/schedule.do"
        if identifier == "P:2018-005392":
            url = "https://www.kca-coffee.org/cms/FrCon/index.do?MENU_ID=2060"
        if url and urlparse(url).scheme not in {"http", "https"}:
            raise ValueError(f"Unsupported source URL: {url}")
        items.append({
            "id": identifier,
            "name": item["qualification_name"],
            "issuer": item["issuer"],
            "rank": item["annual_priority_rank"],
            "source_url": url,
            "prior_status": item["initial_status"],
            "prior_audit": item["initial_audit_path"],
            "recheck_audits": item["recheck_audits"],
            "special_audit": str(NILE.name) if identifier in nile_ids else
                             str(HOSPITAL.name) if identifier in hospital_items else None,
        })
    urls = sorted({item["source_url"] for item in items if item["source_url"]})
    with ThreadPoolExecutor(max_workers=4) as executor:
        pages = list(executor.map(fetch, urls))
    by_url = {page["url"]: page for page in pages}
    OUTPUT.write_text(json.dumps({
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "purpose": "Recheck official public source accessibility, not proof that every exam date is published",
        "prior_priority_audit_sha256": sha256(PRIORITY.read_bytes()),
        "prior_nile_audit_sha256": sha256(NILE.read_bytes()),
        "prior_hospital_audit_sha256": sha256(HOSPITAL.read_bytes()),
        "qualifications": len(items),
        "unique_urls": len(urls),
        "http_200_pages": sum(page.get("status") == 200 for page in pages),
        "items": [{**item, "page": by_url.get(item["source_url"])} for item in items],
        "pages": pages,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "qualifications": len(items),
        "unique_urls": len(urls),
        "http_200_pages": sum(page.get("status") == 200 for page in pages),
        "visible_2027_pages_for_manual_review": [page["url"] for page in pages
            if page.get("visible_2027_count", 0)],
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
