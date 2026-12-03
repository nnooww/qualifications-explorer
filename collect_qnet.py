"""Capture the current Q-Net qualification list and per-code exam schedules.

Usage:
    python collect_qnet.py --year 2026
    python collect_qnet.py --year 2026 --refresh

The legacy Q-Net API currently responds without a key, but its published
contract requires one. This script is for an initial research snapshot only;
deployed refresh jobs should use an approved key and a supported HTTPS API.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import xml.etree.ElementTree as ET
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests


ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw"
KST = timezone(timedelta(hours=9))
BASE = "http://openapi.q-net.or.kr/api/service/rest"
CATALOG_URL = f"{BASE}/InquiryListNationalQualifcationSVC/getList"
SCHEDULE_URL = f"{BASE}/InquiryTestInformationNTQSVC/getJMList"
CATALOG_SOURCE = "https://www.data.go.kr/data/15003024/openapi.do"
SCHEDULE_SOURCE = "https://www.data.go.kr/data/15003029/openapi.do"


def retrieved_at(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime, KST).isoformat(timespec="seconds")


def save_atomic(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".part")
    temporary.write_bytes(content)
    temporary.replace(path)


def read_xml(content: bytes) -> list[dict[str, str]]:
    root = ET.fromstring(content)
    result = root.findtext(".//resultCode")
    if result != "00":
        message = root.findtext(".//resultMsg")
        raise ValueError(f"Q-Net API result {result}: {message}")
    return [
        {child.tag: (child.text or "").strip() for child in item}
        for item in root.findall(".//item")
    ]


def request_xml(url: str, params: dict[str, str]) -> bytes:
    for attempt in range(3):
        try:
            response = requests.get(
                url,
                params=params,
                headers={"User-Agent": "QualificationsResearch/0.1"},
                timeout=(15, 60),
            )
            response.raise_for_status()
            read_xml(response.content)
            return response.content
        except (requests.RequestException, ET.ParseError, ValueError):
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)
    raise AssertionError("unreachable")


def api_params(service_key: str | None, **params: str) -> dict[str, str]:
    result = dict(params)
    if service_key:
        result["ServiceKey"] = service_key
    return result


def write_jsonl(path: Path, records: list[dict]) -> None:
    content = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in records)
    save_atomic(path, content.encode("utf-8"))


def collect_schedule(code: str, year_dir: Path, key: str | None, refresh: bool) -> tuple[str, Path, bool]:
    target = year_dir / f"{code}.xml"
    if target.exists() and not refresh:
        try:
            read_xml(target.read_bytes())
            return code, target, True
        except (ET.ParseError, ValueError):
            pass
    content = request_xml(SCHEDULE_URL, api_params(key, jmCd=code))
    save_atomic(target, content)
    return code, target, False


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--year", type=int, default=datetime.now(KST).year)
    parser.add_argument("--refresh", action="store_true", help="Fetch schedules again instead of using cached XML")
    parser.add_argument("--max-codes", type=int, help="Collect only this many codes for a trial run")
    parser.add_argument("--allow-http-key", action="store_true", help="Explicitly permit sending an API key over the legacy HTTP endpoint")
    args = parser.parse_args()
    if args.year != datetime.now(KST).year:
        parser.error("This legacy endpoint only serves the current year")
    if args.max_codes is not None and args.max_codes <= 0:
        parser.error("--max-codes must be positive")

    key = os.environ.get("QNET_SERVICE_KEY") or os.environ.get("DATA_GO_KR_API_KEY")
    if key and not args.allow_http_key:
        parser.error("The legacy API uses HTTP. Pass --allow-http-key to send a key, or unset the key for a one-time keyless snapshot")

    RAW.mkdir(exist_ok=True)
    catalog_xml = RAW / "qnet_catalog.xml"
    if not catalog_xml.exists() or args.refresh:
        save_atomic(catalog_xml, request_xml(CATALOG_URL, api_params(key)))
    catalog = read_xml(catalog_xml.read_bytes())
    codes = sorted({row["jmcd"] for row in catalog if row.get("jmcd")})
    code_info = {row["jmcd"]: row for row in catalog if row.get("jmcd")}
    if args.max_codes:
        codes = codes[: args.max_codes]
    write_jsonl(RAW / "qnet_catalog.jsonl", catalog)

    year_dir = RAW / f"qnet_schedule_xml_{args.year}"
    year_dir.mkdir(exist_ok=True)
    completed: dict[str, Path] = {}
    cached = 0
    failed: dict[str, str] = {}
    # Two workers and a half-second dispatch interval keep requests modest.
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = {}
        for code in codes:
            futures[pool.submit(collect_schedule, code, year_dir, key, args.refresh)] = code
            time.sleep(0.5)
        for future in as_completed(futures):
            code = futures[future]
            try:
                _, path, was_cached = future.result()
                completed[code] = path
                cached += was_cached
            except (requests.RequestException, ET.ParseError, ValueError) as exc:
                failed[code] = str(exc)
            count = len(completed) + len(failed)
            if count % 50 == 0 or count == len(codes):
                print(f"Schedules: {count}/{len(codes)} codes; failures: {len(failed)}", flush=True)

    rows = []
    no_schedule_codes = []
    for code in sorted(completed):
        path = completed[code]
        items = read_xml(path.read_bytes())
        if not items:
            no_schedule_codes.append(code)
        for index, item in enumerate(items, start=1):
            rows.append(
                {
                    "jmcd": code,
                    "qualification_name": code_info.get(code, {}).get("jmfldnm", ""),
                    "qualification_type": code_info.get(code, {}).get("qualgbcd", ""),
                    "source_item_index": index,
                    "source_url": SCHEDULE_SOURCE,
                    "request_url_without_key": f"{SCHEDULE_URL}?jmCd={code}",
                    "retrieved_at_kst": retrieved_at(path),
                    "schedule": item,
                }
            )
    write_jsonl(RAW / f"qnet_schedule_{args.year}.jsonl", rows)
    manifest = {
        "year": args.year,
        "catalog_source_url": CATALOG_SOURCE,
        "catalog_request_url_without_key": CATALOG_URL,
        "catalog_retrieved_at_kst": retrieved_at(catalog_xml),
        "catalog_count": len(catalog),
        "catalog_types": dict(Counter(row.get("qualgbcd", "") for row in catalog)),
        "requested_codes": len(codes),
        "completed_codes": len(completed),
        "cached_codes": cached,
        "no_schedule_codes": no_schedule_codes,
        "schedule_rows": len(rows),
        "failed_codes": failed,
        "schedule_source_url": SCHEDULE_SOURCE,
        "schedule_request_url_without_key": SCHEDULE_URL,
        "key_supplied": bool(key),
        "keyless_access_is_undocumented": not bool(key),
        "generated_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
    }
    save_atomic(
        ROOT / "qnet_manifest.json",
        (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
    )
    print(
        f"Catalog: {len(catalog)}; schedule rows: {len(rows)}; "
        f"codes with no schedule: {len(no_schedule_codes)}; failures: {len(failed)}",
        flush=True,
    )
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
