"""Inspect the PQI-linked Korean Education Culture Association exam notices."""

from __future__ import annotations

import hashlib
import json
import re
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
PQI = ROOT / "audit_private_batch_d_20261125.json"
ARCHIVE = ROOT / "raw/private_batch_d_keca_legacy_notices_20261127.zip"
AUDIT = ROOT / "audit_private_batch_d_keca_links_20261127.json"
KST = timezone(timedelta(hours=9))


def fetch(item: dict) -> tuple[dict, bytes]:
    href = item["schedule_site_links"][0]["href"]
    match = re.fullmatch(r"javascript:homePage\('([^']+)'\);", href)
    if not match:
        raise ValueError(f"Unexpected PQI site link: {item['id']}")
    url = "http://" + match.group(1)
    response = requests.get(url, timeout=18)
    response.raise_for_status()
    if "sub4587.dahanw.gethompy.com/gnuboard4/bbs/board.php" not in response.url:
        raise ValueError(f"Unexpected issuer host: {response.url}")
    page = BeautifulSoup(response.content, "html.parser", from_encoding="euc-kr")
    title = page.title.get_text(" ", strip=True) if page.title else ""
    years = sorted(set(re.findall(r"20\d{2}", title)))
    if not title or "자격검정 시행일정" not in title:
        raise ValueError(f"Issuer notice title missing: {item['id']}: {title}")
    return ({
        "id": item["id"],
        "name": item["name"],
        "url": url,
        "title": title,
        "title_years": years,
        "name_in_title": item["name"] in title,
        "sha256": hashlib.sha256(response.content).hexdigest(),
        "archive_member": item["registration_number"] + ".html",
    }, response.content)


def main() -> None:
    audit = json.loads(PQI.read_text(encoding="utf-8"))
    items = [item for item in audit["items"]
             if item["issuer"] == "한국교육문화협회" and item["schedule_site_links"]]
    if len(items) != 45 or any(len(item["schedule_site_links"]) != 1 for item in items):
        raise ValueError("Expected 45 exact PQI-linked issuer notices")
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(fetch, items))
    with zipfile.ZipFile(ARCHIVE, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for record, content in results:
            archive.writestr(record["archive_member"], content)
    records = [record for record, _ in results]
    AUDIT.write_text(json.dumps({
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "scope": "All 45 current PQI registrations with an issuer notice URL; old notices are not future exam dates",
        "records_checked": len(records),
        "title_year_counts": dict(Counter(year for record in records for year in record["title_years"])),
        "name_in_title_count": sum(record["name_in_title"] for record in records),
        "archive_path": str(ARCHIVE.relative_to(ROOT)).replace("\\", "/"),
        "archive_sha256": hashlib.sha256(ARCHIVE.read_bytes()).hexdigest(),
        "items": records,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "records_checked": len(records),
        "title_year_counts": dict(Counter(year for record in records for year in record["title_years"])),
        "name_in_title_count": sum(record["name_in_title"] for record in records),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
