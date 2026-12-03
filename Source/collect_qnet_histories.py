"""Collect Q-Net qualification name histories for manual alias review.

The Q-Net detail page embeds its history as HTML after a ``변천과정`` label.
Some qualifications, especially professional qualifications, have no history
field. A fixed textarea index is unsafe because the fields differ by type.

Usage:
    python collect_qnet_histories.py
    python collect_qnet_histories.py --codes 6921 7862 9500 --refresh

The candidate file is a review queue. It is never imported into search by
this script, because a history can describe a merger or an unrelated name.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw"
CATALOG = RAW / "qnet_catalog.jsonl"
OUTPUT = RAW / "qnet_name_histories.jsonl"
REVIEW = RAW / "qnet_name_alias_candidates.jsonl"
MANIFEST = ROOT / "qnet_histories_manifest.json"
KST = timezone(timedelta(hours=9))
DETAIL_URL = "https://www.q-net.or.kr/crf005.do"
HEADERS = {"User-Agent": "QualificationsResearch/0.1 (public Q-Net pages)"}
NAME = re.compile(
    r"[가-힣A-Za-z0-9·().+\-]{2,60}"
    r"(?:산업기사|기술사|기능장|기능사|기사)(?:\s*[12]급)?"
)
PROSE_CHANGE = re.compile(
    rf"({NAME.pattern})\s*로\s*(?:명칭\s*)?(?:변경|신설)"
)
GENERIC_NAMES = {"산업기사", "기술사", "기능장", "기능사", "기사"}


def now_kst() -> str:
    return datetime.now(KST).isoformat(timespec="seconds")


def write_atomic(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(path.suffix + ".part")
    part.write_bytes(content)
    part.replace(path)


def write_jsonl(path: Path, rows: list[dict]) -> str:
    content = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    data = content.encode("utf-8")
    write_atomic(path, data)
    return hashlib.sha256(data).hexdigest()


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def request_url(code: str) -> str:
    return f"{DETAIL_URL}?id=crf00503s01&jmCd={code}&jmInfoDivCcd=A0"


def fetch_history(catalog_row: dict) -> dict:
    code = catalog_row["jmcd"]
    url = request_url(code)
    for attempt in range(3):
        try:
            response = requests.get(url, headers=HEADERS, timeout=(15, 45))
            response.raise_for_status()
            break
        except requests.RequestException:
            if attempt == 2:
                raise
            time.sleep(2**attempt)

    soup = BeautifulSoup(response.text, "html.parser")
    label = next(
        (tag for tag in soup.find_all("b") if tag.get_text(" ", strip=True) == "변천과정"),
        None,
    )
    area = label.find_next("textarea") if label else None
    if area:
        body = area.body or area
        history_html = area.decode_contents()
        history_text = body.get_text(" ", strip=True)
        tables = [
            [
                [cell.get_text(" ", strip=True) for cell in tr.find_all(["th", "td"], recursive=False)]
                for tr in table.find_all("tr")
            ]
            for table in body.find_all("table")
        ]
        status = "history" if history_text else "empty_history"
    else:
        history_html = ""
        history_text = ""
        tables = []
        status = "not_provided"

    page_text = soup.get_text(" ", strip=True)
    catalog_name = catalog_row.get("jmfldnm", "")
    return {
        "qnet_code": code,
        "qualification_name": catalog_name,
        "qualification_type": catalog_row.get("qualgbcd", ""),
        "series_name": catalog_row.get("seriesnm", ""),
        "status": status,
        "catalog_name_visible_on_page": catalog_name in page_text,
        "history_html": history_html,
        "history_text": history_text,
        "history_table_rows": tables,
        "page_sha256": hashlib.sha256(response.content).hexdigest(),
        "source_url": url,
        "retrieved_at_kst": now_kst(),
    }


def candidates_from_history(row: dict) -> list[dict]:
    if row["status"] != "history":
        return []
    current = re.sub(r"\s+", "", row["qualification_name"])
    found: dict[str, set[str]] = {}

    # A chronological table with the current name in its last column often
    # contains former names in preceding columns. Keep all as review candidates.
    for table in row["history_table_rows"]:
        for cells in table:
            compact = [re.sub(r"\s+", "", cell) for cell in cells]
            current_positions = [i for i, cell in enumerate(compact) if current and current in cell]
            if not current_positions:
                continue
            for cell in cells[: max(current_positions)]:
                for match in NAME.finditer(cell):
                    alias = re.sub(r"\s+", "", match.group())
                    if alias != current and alias not in GENERIC_NAMES:
                        found.setdefault(alias, set()).add("history_table")

    for match in PROSE_CHANGE.finditer(row["history_text"]):
        alias = re.sub(r"\s+", "", match.group(1))
        if alias != current and alias not in GENERIC_NAMES:
            found.setdefault(alias, set()).add("prose_change_phrase")

    return [
        {
            "qnet_code": row["qnet_code"],
            "qualification_name": row["qualification_name"],
            "alias_candidate": alias,
            "methods": sorted(methods),
            "review_status": "needs_review",
            "catalog_name_visible_on_page": row["catalog_name_visible_on_page"],
            "history_excerpt": row["history_text"][:500],
            "source_url": row["source_url"],
        }
        for alias, methods in sorted(found.items())
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh", action="store_true", help="Fetch already collected codes again")
    parser.add_argument("--codes", nargs="+", help="Only fetch these Q-Net codes")
    parser.add_argument("--workers", type=int, default=4, help="Concurrent requests, maximum 4")
    args = parser.parse_args()
    if not 1 <= args.workers <= 4:
        parser.error("--workers must be between 1 and 4")

    catalog = [row for row in read_jsonl(CATALOG) if row.get("jmcd")]
    catalog_by_code = {row["jmcd"]: row for row in catalog}
    if args.codes:
        unknown = sorted(set(args.codes) - set(catalog_by_code))
        if unknown:
            parser.error(f"Unknown Q-Net codes: {', '.join(unknown)}")
        codes = sorted(set(args.codes))
    else:
        codes = sorted(catalog_by_code)

    existing = {row["qnet_code"]: row for row in read_jsonl(OUTPUT)}
    pending = [code for code in codes if args.refresh or code not in existing]
    failed: dict[str, str] = {}
    fetched = 0
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {}
        for code in pending:
            futures[pool.submit(fetch_history, catalog_by_code[code])] = code
            time.sleep(0.15)
        for future in as_completed(futures):
            code = futures[future]
            try:
                existing[code] = future.result()
                fetched += 1
            except (requests.RequestException, ValueError) as exc:
                failed[code] = str(exc)
            completed = fetched + len(failed)
            if completed % 25 == 0 or completed == len(pending):
                print(f"Histories: {completed}/{len(pending)} fetched; failures: {len(failed)}", flush=True)
                write_jsonl(OUTPUT, [existing[c] for c in sorted(existing)])

    records = [existing[c] for c in sorted(existing)]
    output_hash = write_jsonl(OUTPUT, records)
    candidates = [candidate for row in records for candidate in candidates_from_history(row)]
    targets_by_alias: dict[str, set[str]] = defaultdict(set)
    for candidate in candidates:
        targets_by_alias[candidate["alias_candidate"]].add(candidate["qnet_code"])
    for candidate in candidates:
        candidate["target_count"] = len(targets_by_alias[candidate["alias_candidate"]])
        candidate["ambiguous_target"] = candidate["target_count"] > 1
    candidate_hash = write_jsonl(REVIEW, candidates)
    manifest = {
        "catalog_source_url": "https://www.data.go.kr/data/15003024/openapi.do",
        "detail_source_url_pattern": f"{DETAIL_URL}?id=crf00503s01&jmCd={{qnet_code}}&jmInfoDivCcd=A0",
        "catalog_codes": len(catalog_by_code),
        "selected_codes": len(codes),
        "stored_codes": len(records),
        "stored_selected_codes": sum(code in existing for code in codes),
        "fetched_this_run": fetched,
        "failed_codes_this_run": failed,
        "status_counts": dict(Counter(row["status"] for row in records)),
        "catalog_name_not_visible_codes": [
            row["qnet_code"] for row in records if not row["catalog_name_visible_on_page"]
        ],
        "status_counts_by_type": {
            qual_type: dict(Counter(row["status"] for row in records if row["qualification_type"] == qual_type))
            for qual_type in sorted({row["qualification_type"] for row in records})
        },
        "review_candidate_count": len(candidates),
        "ambiguous_review_aliases": sum(len(targets) > 1 for targets in targets_by_alias.values()),
        "history_jsonl_sha256": output_hash,
        "review_jsonl_sha256": candidate_hash,
        "generated_at_kst": now_kst(),
        "review_candidates_are_not_search_aliases": True,
    }
    write_atomic(MANIFEST, (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    print(
        f"Stored: {len(records)}; with history: {manifest['status_counts'].get('history', 0)}; "
        f"review candidates: {len(candidates)}; failures: {len(failed)}",
        flush=True,
    )
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
