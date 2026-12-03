"""Collect the Q-Net integrated annual exam schedule with an approved API key.

Set DATA_GO_KR_SERVICE_KEY to the decoded key issued by data.go.kr, then run:
    python collect_integrated_schedule.py 2027

The key is sent only to the official API and is never saved to files or logs.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests


ROOT = Path(__file__).resolve().parent
API = "https://apis.data.go.kr/B490007/qualExamSchd/getQualExamSchdList"
SOURCE = "https://www.data.go.kr/data/15074408/openapi.do"


def items_from(body: dict) -> list[dict]:
    items = body.get("items") or {}
    if isinstance(items, list):
        return items
    records = items.get("item", [])
    if isinstance(records, dict):
        return [records]
    return records


def collect(year: int, key: str, page_size: int = 50) -> tuple[list[dict], int]:
    session = requests.Session()
    records = []
    page = 1
    expected = None
    while True:
        for attempt in range(3):
            try:
                response = session.get(
                    API,
                    params={
                        "serviceKey": key,
                        "numOfRows": page_size,
                        "pageNo": page,
                        "dataFormat": "json",
                        "implYy": year,
                    },
                    timeout=(10, 20 if page_size <= 10 else 60),
                )
                response.raise_for_status()
                break
            except requests.RequestException:
                if attempt == 2:
                    # Requests exceptions may embed the full URL and service key.
                    raise RuntimeError("Official Q-Net API request failed") from None
                time.sleep(attempt + 1)
        try:
            payload = response.json()
            data = payload.get("response", payload)
            if "OpenAPI_ServiceResponse" in payload:
                gateway = payload["OpenAPI_ServiceResponse"].get("cmmMsgHeader", {})
                reason = gateway.get("returnReasonCode", "unknown")
                raise RuntimeError(f"Official Q-Net API gateway error: {reason}")
            if not isinstance(data, dict) or "header" not in data or "body" not in data:
                raise ValueError("Missing schedule header or body")
        except (ValueError, AttributeError) as exc:
            raise RuntimeError("Official API did not return the documented JSON response") from exc
        header = data.get("header", {})
        if str(header.get("resultCode")) != "00":
            raise RuntimeError(f"Official API error: {header.get('resultCode')} {header.get('resultMsg')}")
        body = data.get("body", {})
        expected = int(body.get("totalCount", 0))
        batch = items_from(body)
        records.extend(batch)
        if len(records) >= expected or not batch:
            break
        page += 1
    if len(records) != expected:
        raise RuntimeError(f"Incomplete API result: {len(records)} of {expected}")
    return records, page


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("year", type=int, help="Exam year, such as 2027")
    parser.add_argument("--page-size", type=int, default=50)
    args = parser.parse_args()
    if not 1 <= args.page_size <= 50:
        parser.error("page size must be between 1 and 50")
    key = os.environ.get("DATA_GO_KR_SERVICE_KEY")
    if not key:
        parser.error("Set DATA_GO_KR_SERVICE_KEY after applying for the official API")
    records, pages = collect(args.year, key, args.page_size)
    raw = ROOT / "raw"
    raw.mkdir(exist_ok=True)
    target = raw / f"qnet_integrated_schedule_{args.year}.jsonl"
    retrieved = datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds")
    payload = "".join(
        json.dumps(
            {"source_id": "15074408", "retrieved_at_kst": retrieved, "item": item},
            ensure_ascii=False,
        ) + "\n"
        for item in records
    )
    target.write_text(payload, encoding="utf-8")
    manifest = {
        "source_id": "15074408",
        "source_url": SOURCE,
        "api_url": API,
        "year": args.year,
        "retrieved_at_kst": retrieved,
        "rows": len(records),
        "pages": pages,
        "raw_path": str(target.relative_to(ROOT)).replace("\\", "/"),
        "sha256": hashlib.sha256(payload.encode("utf-8")).hexdigest(),
    }
    (ROOT / f"integrated_schedule_manifest_{args.year}.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Collected {len(records)} official schedule rows for {args.year}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
