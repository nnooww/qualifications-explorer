"""Verify missing institution names against each official Q-Net item page.

Reads only qualifications that already have a Q-Net code and no institution.
The page's item name must match the catalog name before its explicit
``시행기관`` field is accepted. This script never changes catalog.sqlite3.

    python collect_qnet_institutions.py
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import time
import unicodedata
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import requests
from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
OUTPUT = ROOT / "qnet_verified_institutions.json"
AUDIT = ROOT / "qnet_institutions_audit.json"
KST = timezone(timedelta(hours=9))
SOURCE_TITLE = "Q-Net 국가자격 종목별 상세정보"
PROVIDER = "한국산업인력공단"
BASE_URL = "https://www.q-net.or.kr/crf005.do?id=crf00503&jmCd={}"
HEADERS = {
    "User-Agent": "QualificationsCatalogAudit/1.0 (public item verification)",
    "Accept-Language": "ko-KR,ko;q=0.9",
}
# Q-Net's detail page uses the shared parent name for these language-specific
# codes. The qualification catalog itself retains the official code/name pair.
TOURIST_GUIDE_VARIANTS = {
    "9624": "관광통역안내사(불어)",
    "9625": "관광통역안내사(독어)",
    "9626": "관광통역안내사(스페인어)",
    "9627": "관광통역안내사(러시아어)",
    "9628": "관광통역안내사(일본어)",
    "9629": "관광통역안내사(중국어)",
    "9631": "관광통역안내사(이탈리아어)",
    "9632": "관광통역안내사(태국어)",
    "9633": "관광통역안내사(베트남어)",
    "9634": "관광통역안내사(말레이/인도네시아어)",
    "9635": "관광통역안내사(아랍어)",
    "9661": "관광통역안내사(영어)",
}


def canonical_name(name: str) -> str:
    return "".join(unicodedata.normalize("NFKC", name).split())


def load_targets() -> list[dict]:
    connection = sqlite3.connect(f"file:{DB.as_posix()}?mode=ro", uri=True)
    try:
        rows = connection.execute(
            "SELECT q.id, q.name, q.family, m.qnet_code, m.qnet_name "
            "FROM qualification q JOIN qnet_catalog_map m ON m.qualification_id=q.id "
            "WHERE q.family IN ('national_technical','national_professional') "
            "AND (q.managing_body IS NULL OR TRIM(q.managing_body)='') "
            "ORDER BY q.family, q.id, m.qnet_code"
        ).fetchall()
    finally:
        connection.close()
    targets = [dict(zip(("id", "name", "family", "qnet_code", "qnet_name"), row))
               for row in rows]
    ids = [item["id"] for item in targets]
    codes = [item["qnet_code"] for item in targets]
    if len(ids) != len(set(ids)) or len(codes) != len(set(codes)):
        raise ValueError("Expected one Q-Net code per missing-institution qualification")
    for item in targets:
        if canonical_name(item["name"]) != canonical_name(item["qnet_name"]):
            raise ValueError(f"Catalog/Q-Net name conflict: {item}")
    return targets


def institution_from_page(soup: BeautifulSoup) -> str | None:
    box = soup.select_one("div.itemTxt")
    if box is None:
        return None
    for entry in box.select("ul.info li"):
        label = entry.find("b")
        if label and label.get_text(" ", strip=True) == "시행기관":
            text = entry.get_text(" ", strip=True)
            value = text.removeprefix("시행기관").strip()
            return value if value and value not in {"-", "없음", "미정"} else None
    return None


def fetch_one(target: dict, timeout: int) -> dict:
    url = BASE_URL.format(target["qnet_code"])
    result = {**target, "source_url": url}
    for attempt in range(2):
        try:
            time.sleep(0.15)
            response = requests.get(url, headers=HEADERS, timeout=timeout)
            if response.status_code >= 500 and attempt == 0:
                time.sleep(0.5)
                continue
            result["http_status"] = response.status_code
            result["final_url"] = response.url
            if response.status_code != 200:
                result["status"] = "http_error"
                return result
            if urlsplit(response.url).hostname not in {"www.q-net.or.kr", "q-net.or.kr"}:
                result["status"] = "unexpected_host"
                return result
            result["html_sha256"] = hashlib.sha256(response.content).hexdigest()
            soup = BeautifulSoup(response.content, "html.parser")
            name_node = soup.select_one("div.itemTxt #jmName")
            page_name = name_node.get_text(" ", strip=True) if name_node else None
            result["page_name"] = page_name
            if not page_name:
                result["status"] = "missing_page_name"
                return result
            institution = institution_from_page(soup)
            result["institution"] = institution
            if canonical_name(page_name) == canonical_name(target["name"]):
                result["status"] = "verified_exact_name" if institution else "missing_institution"
            elif (target["family"] == "national_professional"
                  and TOURIST_GUIDE_VARIANTS.get(target["qnet_code"]) == target["name"]
                  and page_name == "관광통역안내사"):
                # A second official CSV record must confirm the base-name
                # institution before this candidate can be accepted below.
                result["status"] = "group_name_candidate" if institution else "missing_institution"
            else:
                result["status"] = "name_mismatch"
            return result
        except requests.RequestException as exc:
            if attempt == 0:
                time.sleep(0.5)
                continue
            result["status"] = "request_error"
            result["error"] = str(exc)
            return result
    raise AssertionError("Request loop did not return")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--timeout", type=int, default=20)
    args = parser.parse_args()
    if not 1 <= args.workers <= 6 or not 5 <= args.timeout <= 60:
        raise ValueError("workers must be 1–6 and timeout must be 5–60 seconds")

    targets = load_targets()
    results = []
    with ThreadPoolExecutor(max_workers=args.workers) as executor:
        pending = {executor.submit(fetch_one, item, args.timeout): item for item in targets}
        for future in as_completed(pending):
            results.append(future.result())
    results.sort(key=lambda item: item["id"])
    group_candidates = [item for item in results if item["status"] == "group_name_candidate"]
    if group_candidates:
        connection = sqlite3.connect(f"file:{DB.as_posix()}?mode=ro", uri=True)
        try:
            base_rows = connection.execute(
                "SELECT id, name, managing_body, source_id FROM qualification "
                "WHERE id=? AND family='national_professional'",
                ("NP:관광통역안내사",),
            ).fetchall()
        finally:
            connection.close()
        valid_base = (len(base_rows) == 1 and base_rows[0][1] == "관광통역안내사"
                      and base_rows[0][3] == "15090299" and bool(base_rows[0][2]))
        for item in group_candidates:
            if valid_base and item["institution"] == base_rows[0][2]:
                item["status"] = "verified_group_name"
                item["base_qualification_id"] = base_rows[0][0]
                item["base_source_id"] = base_rows[0][3]
            else:
                item["status"] = "group_institution_conflict"
    counts = Counter(item["status"] for item in results)
    verified = [item for item in results if item["status"].startswith("verified_")]
    by_id = {
        item["id"]: {
            "name": item["name"],
            "institution": item["institution"],
            "source_url": item["source_url"],
            "source_title": SOURCE_TITLE,
            "provider": PROVIDER,
        }
        for item in verified
    }
    retrieved_at = datetime.now(KST).isoformat(timespec="seconds")
    OUTPUT.write_text(json.dumps({
        "retrieved_at_kst": retrieved_at,
        "source_title": SOURCE_TITLE,
        "provider": PROVIDER,
        "target_count": len(targets),
        "verified_count": len(verified),
        "by_id": by_id,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    AUDIT.write_text(json.dumps({
        "retrieved_at_kst": retrieved_at,
        "target_count": len(targets),
        "status_counts": dict(counts),
        "results": results,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"targets": len(targets), "status_counts": dict(counts),
                      "output": str(OUTPUT), "audit": str(AUDIT)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
