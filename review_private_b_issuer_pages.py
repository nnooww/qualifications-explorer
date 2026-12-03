"""Probe the official issuer URLs linked from PQI for private-b priorities.

The probe records access and source evidence. It does not treat a landing page
without a date as proof that the issuer has no published examination.
"""

from __future__ import annotations

import concurrent.futures
import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent
AUDIT = ROOT / "audit_private_published_b_20261125.json"
KST = timezone(timedelta(hours=9))


def official_url(item: dict) -> str | None:
    pointers = item.get("pqi_schedule_pointers", [])
    site = next((pointer["url"] for pointer in pointers
                 if pointer["kind"] == "issuer_schedule_site"), None)
    return site or item.get("issuer_website")


def probe(item: dict) -> dict:
    url = official_url(item)
    if not url:
        return {"status": "no_public_issuer_website", "url": None}
    try:
        headers = {"User-Agent": "Mozilla/5.0 (compatible; QualificationsScheduleAudit/1.0)"}
        try:
            response = requests.get(url, timeout=15, headers=headers)
            requested_url = url
        except requests.RequestException:
            if not url.startswith("https://"):
                raise
            requested_url = "http://" + url.removeprefix("https://")
            response = requests.get(requested_url, timeout=15, headers=headers)
        raw = response.content
        page = BeautifulSoup(raw, "html.parser")
        text = page.get_text(" ", strip=True)
        if response.status_code >= 400:
            status = "inaccessible_http"
        elif ("Attention Required!" in text and "Cloudflare" in text) or "자동등록방지" in text:
            status = "inaccessible_anti_bot"
        elif len(text) < 120:
            status = "javascript_application_or_empty"
        else:
            status = "issuer_page_retrieved_schedule_review_needed"
        path = ROOT / "raw" / f"private_b_issuer_{item['registration_number']}_20261125.html"
        path.write_bytes(raw)
        matches = list(re.finditer(r"(?:2027|2026|시험일정|검정일정|접수일정)", text))
        return {
            "status": status, "url": url, "requested_url": requested_url,
            "final_url": response.url,
            "http_status": response.status_code, "bytes": len(raw),
            "raw_path": str(path.relative_to(ROOT)).replace("\\", "/"),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "title": page.title.get_text(" ", strip=True) if page.title else None,
            "schedule_contexts": [text[max(0, m.start()-55):m.end()+100] for m in matches[:4]],
        }
    except requests.RequestException as error:
        return {"status": "inaccessible_network", "url": url,
                "error": type(error).__name__ + ": " + str(error)[:180]}


def main() -> None:
    audit = json.loads(AUDIT.read_text(encoding="utf-8"))
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(probe, item) for item in audit["items"]]
        for item, future in zip(audit["items"], futures):
            item["issuer_page_probe"] = future.result()
    audit["issuer_pages_checked_at_kst"] = datetime.now(KST).isoformat(timespec="seconds")
    AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    counts = {}
    for item in audit["items"]:
        state = item["issuer_page_probe"]["status"]
        counts[state] = counts.get(state, 0) + 1
    print(json.dumps(counts, ensure_ascii=False))


if __name__ == "__main__":
    main()
