"""Download official qualification CSV snapshots from data.go.kr.

Run: python collect_files.py
The portal changes attachment IDs when a dataset is revised, so this script
resolves the current attachment from each dataset page on every run.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests


ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw"
MANIFEST = ROOT / "manifest.json"
PORTAL = "https://www.data.go.kr"
KST = timezone(timedelta(hours=9))
DOWNLOAD_CALL = re.compile(r"fileDetailObj\.fn_fileDataDown\(([^)]*)\)")
QUOTED_ARG = re.compile(r"'([^']*)'")
UPDATED_AT = re.compile(r'id="updtDt"[^>]*value="([^"]+)"')


def inspect_csv(path: Path) -> tuple[str, list[str], int]:
    csv.field_size_limit(2**31 - 1)
    for encoding in ("utf-8-sig", "cp949", "euc-kr"):
        try:
            with path.open("r", encoding=encoding, newline="") as handle:
                reader = csv.reader(handle)
                columns = next(reader)
                count = sum(1 for _ in reader)
            if not columns or any("<html" in name.lower() for name in columns):
                raise ValueError("The response is not a CSV file")
            return encoding, columns, count
        except UnicodeDecodeError:
            continue
    raise ValueError(f"Unknown CSV encoding: {path}")


def collect_one(session: requests.Session, source: dict) -> dict:
    page = session.get(source["url"], timeout=(15, 60))
    page.raise_for_status()
    match = DOWNLOAD_CALL.search(page.text)
    if not match:
        raise ValueError("The dataset page has no downloadable attachment")
    args = QUOTED_ARG.findall(match.group(1))
    if len(args) != 5 or args[0] != source["id"]:
        raise ValueError(f"Unexpected download arguments: {args}")

    lookup = session.get(
        f"{PORTAL}/tcs/dss/selectFileDataDownload.do",
        params={
            "publicDataPk": args[0],
            "publicDataDetailPk": args[1],
            "atchFileId": args[2],
            "fileDetailSn": args[3],
            "publicDataTyCode": "PR0051",
        },
        timeout=(15, 60),
    )
    lookup.raise_for_status()
    detail = lookup.json()
    if detail.get("status") is not True:
        raise ValueError(f"Attachment lookup failed: {detail.get('error')}")
    attachment_id = detail["atchFileId"]
    file_number = detail["fileDetailSn"]

    RAW.mkdir(exist_ok=True)
    target = RAW / f"{source['slug']}.csv"
    temporary = RAW / f".{source['slug']}.part"
    digest = hashlib.sha256()
    size = 0
    download_url = f"{PORTAL}/cmm/cmm/fileDownload.do"
    try:
        with session.get(
            download_url,
            params={
                "atchFileId": attachment_id,
                "fileDetailSn": file_number,
                "dataNm": source["slug"],
            },
            stream=True,
            timeout=(15, 180),
        ) as response:
            response.raise_for_status()
            content_type = response.headers.get("Content-Type", "")
            if "html" in content_type.lower():
                raise ValueError(f"Unexpected HTML download: {content_type}")
            with temporary.open("wb") as output:
                for chunk in response.iter_content(chunk_size=1024 * 1024):
                    if chunk:
                        output.write(chunk)
                        digest.update(chunk)
                        size += len(chunk)
        if size < 10:
            raise ValueError(f"Download is unexpectedly small: {size} bytes")
        encoding, columns, rows = inspect_csv(temporary)
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)

    updated = UPDATED_AT.search(page.text)
    return {
        "id": source["id"],
        "slug": source["slug"],
        "title": source["title"],
        "provider": source["provider"],
        "role": source["role"],
        "cadence": source["cadence"],
        "source_url": source["url"],
        "source_modified_at": updated.group(1) if updated else None,
        "retrieved_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "attachment_id": attachment_id,
        "file_number": file_number,
        "raw_path": str(target.relative_to(ROOT)).replace("\\", "/"),
        "bytes": size,
        "sha256": digest.hexdigest(),
        "encoding": encoding,
        "columns": columns,
        "rows": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", nargs="*", help="Optional source slugs to update")
    args = parser.parse_args()
    sources = json.loads((ROOT / "sources.json").read_text(encoding="utf-8"))
    selected = [s for s in sources if not args.only or s["slug"] in args.only]
    if args.only and len(selected) != len(set(args.only)):
        parser.error("Unknown source slug in --only")

    old = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.exists() else {}
    results = {entry["slug"]: entry for entry in old.get("datasets", [])}
    session = requests.Session()
    session.headers.update({"User-Agent": "QualificationsResearch/0.1 (public dataset snapshot)"})
    failures = 0
    for source in selected:
        try:
            result = collect_one(session, source)
            results[source["slug"]] = result
            print(f"OK {source['slug']}: {result['rows']:,} rows, {result['bytes']:,} bytes", flush=True)
        except (requests.RequestException, ValueError, KeyError, csv.Error) as exc:
            failures += 1
            print(f"ERROR {source['slug']}: {exc}", file=sys.stderr, flush=True)
    ordered = [results[s["slug"]] for s in sources if s["slug"] in results]
    MANIFEST.write_text(
        json.dumps({"datasets": ordered}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Collected {len(ordered)}/{len(sources)} datasets; failures this run: {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
