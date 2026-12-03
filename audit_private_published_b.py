"""Check PQI identities and official schedule pointers for priority ranks 56-107.

This is a discovery audit, not a date importer. A PQI schedule attachment can
contain past dates or a provider-specific process, so its presence alone never
creates an exam event.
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
PRIORITY = ROOT / "private_schedule_priority_audit.json"
PQI_PAGES = ROOT / "tmp" / "pqi_pages" / "20261125"
RAW = ROOT / "raw"
OUTPUT = ROOT / "audit_private_published_b_20261125.json"
KST = timezone(timedelta(hours=9))


def pqi_detail_ids(registrations: set[str]) -> dict[str, str]:
    found: dict[str, str] = {}
    for path in sorted(PQI_PAGES.glob("page_*.json")):
        for record in json.loads(path.read_text(encoding="utf-8"))["records"]:
            number = record.get("registration_number")
            if number in registrations:
                detail_id = str(record.get("pqi_detail_id") or "")
                if not detail_id or number in found:
                    raise ValueError(f"Missing or duplicate PQI detail ID: {number}")
                found[number] = detail_id
    if set(found) != registrations:
        raise ValueError(f"PQI identities missing: {registrations - set(found)}")
    return found


def _detail_value(table: BeautifulSoup, label: str):
    heading = table.find("th", string=lambda value: value and value.strip() == label)
    return heading.find_next_sibling("td") if heading else None


def check_one(item: dict, detail_id: str) -> dict:
    number = item["id"].removeprefix("P:")
    url = f"https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId={detail_id}"
    result = {
        "rank": item["rank"], "qualification_id": item["id"],
        "qualification_name": item["name"], "registration_number": number,
        "issuer": item["managing_body"], "issuer_website": item["website"],
        "pqi_url": url, "pqi_detail_id": detail_id,
    }
    try:
        response = requests.get(url, timeout=18)
        response.raise_for_status()
        raw = response.content
        page = BeautifulSoup(raw, "html.parser")
        table = page.select_one("table.gov_qul_info")
        if table is None:
            raise ValueError("PQI basic-information table missing")
        reg_cell = _detail_value(table, "등록번호")
        name_cell = _detail_value(table, "자격명")
        issuer_cell = _detail_value(table, "자격발급기관")
        schedule_cell = _detail_value(table, "검정시행일정")
        if not all((reg_cell, name_cell, issuer_cell, schedule_cell)):
            raise ValueError("PQI identity or schedule cell missing")
        pqi_number = reg_cell.get_text(" ", strip=True)
        pqi_name = name_cell.get_text(" ", strip=True).split(" (")[0].strip()
        pqi_issuer = issuer_cell.get_text(" ", strip=True).split(" (TEL")[0].strip()
        if pqi_number != number or pqi_name != item["name"] or pqi_issuer != item["managing_body"]:
            raise ValueError(f"PQI identity differs: {(pqi_number, pqi_name, pqi_issuer)}")
        raw_path = RAW / f"private_b_pqi_{number}_20261125.html"
        raw_path.write_bytes(raw)
        pointers = []
        for link in schedule_cell.find_all("a"):
            href = link.get("href", "")
            title = link.get_text(" ", strip=True)
            if "downFile(" in href:
                pointers.append({"kind": "pqi_attachment", "title": title, "href": href})
            elif "homePage(" in href:
                match = re.search(r"homePage\('([^']+)'\)", href)
                if match:
                    official_url = match.group(1)
                    if not official_url.startswith("http"):
                        official_url = "https://" + official_url
                    pointers.append({"kind": "issuer_schedule_site", "url": official_url})
        result.update({
            "status": "official_schedule_review_needed",
            "identity_verified": True,
            "pqi_raw_path": str(raw_path.relative_to(ROOT)).replace("\\", "/"),
            "pqi_sha256": hashlib.sha256(raw).hexdigest(),
            "pqi_schedule_pointers": pointers,
        })
    except Exception as error:
        result.update({"status": "inaccessible_or_identity_conflict", "error": str(error)})
    return result


def audit() -> dict:
    source = json.loads(PRIORITY.read_text(encoding="utf-8"))["items"][55:107]
    items = [{**item, "rank": rank} for rank, item in enumerate(source, start=56)]
    ids = pqi_detail_ids({item["id"].removeprefix("P:") for item in items})
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(check_one, item, ids[item["id"].removeprefix("P:")])
                   for item in items]
        checked = [future.result() for future in futures]
    return {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "scope": "Priority private qualifications ranks 56-107; 2025 annual acquisitions above 1,000 with no saved future date at input snapshot",
        "interpretation": "Annual acquisitions are only a research priority, not cumulative acquisitions or a deletion criterion. A PQI schedule pointer is not a published future exam date.",
        "items": checked,
    }


if __name__ == "__main__":
    result = audit()
    OUTPUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "checked": len(result["items"]),
        "identity_verified": sum(bool(item.get("identity_verified")) for item in result["items"]),
        "with_schedule_pointer": sum(bool(item.get("pqi_schedule_pointers")) for item in result["items"]),
        "errors": [{"id": item["qualification_id"], "error": item["error"]}
                   for item in result["items"] if "error" in item],
    }, ensure_ascii=False))
