"""Check the PQI schedule field for five private qualification issuers (batch E).

PQI registration is not evidence of a future exam. This audit checks exact
registration identity and archives the official detail pages, but imports no
exam events without a dated issuer announcement for that qualification.
"""

from __future__ import annotations

import concurrent.futures
import hashlib
import json
import sqlite3
import zipfile
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
PQI_PAGES = ROOT / "tmp" / "pqi_pages" / "20261125"
ARCHIVE = ROOT / "raw" / "private_batch_e_pqi_details_20261127.zip"
OUTPUT = ROOT / "audit_private_batch_e_20261127.json"
KST = timezone(timedelta(hours=9))
ISSUERS = (
    "한국생산성본부",
    "한국전문상담학회",
    "사단법인한국대학평생교육원협의회",
    "(주)학지사에듀",
    "(재)국제평생교육개발원",
)


def pqi_ids(numbers: set[str]) -> dict[str, str]:
    found = {}
    for path in sorted(PQI_PAGES.glob("page_*.json")):
        for record in json.loads(path.read_text(encoding="utf-8"))["records"]:
            number = record.get("registration_number")
            if number in numbers:
                detail_id = str(record.get("pqi_detail_id") or "")
                if not detail_id or number in found:
                    raise ValueError(f"PQI ID missing or duplicated for {number}")
                found[number] = detail_id
    if set(found) != numbers:
        raise ValueError(f"Missing PQI detail IDs: {sorted(numbers - set(found))}")
    return found


def cell(table: BeautifulSoup, label: str):
    heading = table.find("th", string=lambda text: text and text.strip() == label)
    return heading.find_next_sibling("td") if heading else None


def fetch_one(qualification: dict, detail_id: str):
    number = qualification["registration_number"]
    url = f"https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId={detail_id}"
    item = {
        "id": qualification["id"],
        "name": qualification["name"],
        "issuer": qualification["managing_body"],
        "registration_number": number,
        "pqi_url": url,
        "issuer_website": qualification["website"],
    }
    try:
        response = requests.get(url, timeout=20)
        response.raise_for_status()
        raw = response.content
        page = BeautifulSoup(raw, "html.parser")
        table = page.select_one("table.gov_qul_info")
        if table is None:
            raise ValueError("PQI detail table missing")
        reg = cell(table, "등록번호")
        name = cell(table, "자격명")
        issuer = cell(table, "자격발급기관")
        schedule = cell(table, "검정시행일정")
        if not all((reg, name, issuer, schedule)):
            raise ValueError("PQI identity or schedule cell missing")
        observed = {
            "registration_number": reg.get_text(" ", strip=True),
            "name": name.get_text(" ", strip=True).split(" (")[0].strip(),
            "issuer": issuer.get_text(" ", strip=True).split(" (TEL")[0].strip(),
        }
        expected = {k: item[k] for k in observed}
        if observed != expected:
            raise ValueError(f"PQI identity mismatch: {observed!r} != {expected!r}")
        schedule_text = schedule.get_text(" ", strip=True)
        schedule_site_links = [
            {"href": anchor.get("href", ""), "text": anchor.get_text(" ", strip=True)}
            for anchor in schedule.find_all("a")
        ]
        issuer_homepage_links = [
            {"href": anchor.get("href", ""), "text": anchor.get_text(" ", strip=True)}
            for anchor in issuer.find_all("a")
        ]
        old_erp_attachment = (
            qualification["managing_body"] == "한국생산성본부"
            and qualification["name"].startswith("ERP")
            and schedule_text.startswith("[ERP자격]2026년_시행공고및검정요강")
        )
        item.update({
            "status": (
                "pqi_past_2026_attachment_only" if old_erp_attachment else
                "pqi_schedule_text_review_needed" if schedule_text else
                "pqi_schedule_site_link_only" if schedule_site_links else
                "pqi_schedule_field_empty"
            ),
            "schedule_text": schedule_text,
            "schedule_site_links": schedule_site_links,
            "issuer_homepage_links": issuer_homepage_links,
            "pqi_sha256": hashlib.sha256(raw).hexdigest(),
            "archive_member": f"{number}.html",
        })
        return item, raw
    except Exception as error:
        item.update({"status": "pqi_detail_check_failed", "error": str(error)})
        return item, None


def audit() -> dict:
    connection = sqlite3.connect(DB)
    connection.row_factory = sqlite3.Row
    marks = ",".join("?" for _ in ISSUERS)
    qualifications = [dict(row) for row in connection.execute(
        f"SELECT id, name, managing_body, registration_number, website "
        f"FROM qualification WHERE family='private' AND status='등록완료' "
        f"AND managing_body IN ({marks}) "
        f"ORDER BY managing_body, registration_number", ISSUERS
    )]
    ids = pqi_ids({q["registration_number"] for q in qualifications})
    ARCHIVE.parent.mkdir(exist_ok=True)
    items = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(fetch_one, q, ids[q["registration_number"]]) for q in qualifications]
        with zipfile.ZipFile(ARCHIVE, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for future in futures:
                item, raw = future.result()
                if raw is not None:
                    archive.writestr(item["archive_member"], raw)
                items.append(item)
    result = {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "scope": "Current local PQI private records for the named five issuer groups; every registration detail checked by exact registration number, name, and issuer",
        "interpretation": "A PQI 검정시행일정 website icon points to a site, not an exam date. Empty fields also do not prove an issuer has no exams. Four KPC ERP entries link to 2026 guideline PDF attachments, which are past-year documents and not 2027 exam dates. Only credential-specific, dated official notices may be imported as future events.",
        "qualifications_checked": len(items),
        "issuer_counts": dict(Counter(item["issuer"] for item in items)),
        "status_counts": dict(Counter(item["status"] for item in items)),
        "past_2026_attachment_ids": [
            item["id"] for item in items if item["status"] == "pqi_past_2026_attachment_only"
        ],
        "archive_path": str(ARCHIVE.relative_to(ROOT)).replace("\\", "/"),
        "archive_sha256": hashlib.sha256(ARCHIVE.read_bytes()).hexdigest(),
        "items": items,
    }
    OUTPUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


if __name__ == "__main__":
    result = audit()
    print(json.dumps({
        "checked": result["qualifications_checked"],
        "status_counts": result["status_counts"],
        "archive_sha256": result["archive_sha256"],
    }, ensure_ascii=False))
