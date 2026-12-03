"""Collect and audit exact Q-Net basic information for blank technical overviews.

    python fill_qnet_technical_overviews_20261201.py --collect
    python fill_qnet_technical_overviews_20261201.py

The audit is read-only to the catalog. Only exact Q-Net code/name matches are
accepted; official CSV values already present in the catalog are untouched.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
RAW = ROOT / "raw" / "qnet_technical_overviews_20261201"
AUDIT = ROOT / "audit_qnet_technical_overviews_20261201.json"
REVIEWED = ROOT / "qnet_technical_reviewed_summaries_20261201.json"
BASE = "https://www.q-net.or.kr/crf005.do"
SPACE = re.compile(r"\s+")


def clean(value: str) -> str:
    return SPACE.sub(" ", value.replace("\xa0", " ")).strip()


def targets() -> list[dict]:
    with sqlite3.connect(f"file:{DB.as_posix()}?mode=ro", uri=True, timeout=15) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute("""
            SELECT q.id, q.name, q.grade, q.managing_body, q.source_id,
                   m.qnet_code, m.qnet_name, m.qnet_qualgbcd
              FROM qualification q JOIN qnet_catalog_map m
                ON m.qualification_id=q.id
             WHERE q.family='national_technical'
               AND COALESCE(TRIM(q.overview),'')=''
             ORDER BY q.id
        """).fetchall()
    result = [dict(row) for row in rows]
    codes = [row["qnet_code"] for row in result]
    if len(codes) != len(set(codes)):
        raise ValueError("Q-Net codes are not unique")
    for row in result:
        if row["name"] != row["qnet_name"] or row["qnet_qualgbcd"] != "T":
            raise ValueError(f"Q-Net technical identity mismatch: {row}")
    return result


def source_url(code: str) -> str:
    return BASE + "?" + urlencode({
        "id": "crf00503s01", "gSite": "Q", "gId": "",
        "jmCd": code, "jmInfoDivCcd": "A0",
    })


def raw_path(code: str) -> Path:
    return RAW / f"{code}.html"


def collect_one(row: dict) -> tuple[str, int]:
    path = raw_path(row["qnet_code"])
    if path.exists():
        return row["id"], path.stat().st_size
    url = source_url(row["qnet_code"])
    last_error = None
    for _ in range(2):
        try:
            response = requests.get(url, timeout=30)
            response.raise_for_status()
            if "text/html" not in response.headers.get("content-type", ""):
                raise ValueError(f"Not HTML: {url}")
            path.write_bytes(response.content)
            return row["id"], len(response.content)
        except (requests.RequestException, ValueError) as error:
            last_error = error
    raise RuntimeError(f"Q-Net request failed: {row['id']} {url}: {last_error}")


def extract(row: dict) -> dict:
    path = raw_path(row["qnet_code"])
    content = path.read_bytes()
    soup = BeautifulSoup(content, "html.parser")
    fields = {}
    expected = row["name"]
    title_mismatches = []
    for textarea in soup.select("textarea[id^=contents_text_]"):
        label_node = textarea.find_previous("b")
        label = clean(label_node.get_text(" ", strip=True)) if label_node else ""
        if not label:
            continue
        title = textarea.select_one("title")
        body = textarea.select_one("body")
        if title and clean(title.get_text(" ", strip=True)) != expected + " " + label:
            title_mismatches.append(clean(title.get_text(" ", strip=True)))
        value = clean(body.get_text(" ", strip=True) if body else textarea.get_text(" ", strip=True))
        if label in fields and fields[label] != value:
            raise ValueError(f"Conflicting Q-Net field {label}: {row['id']}")
        fields[label] = value
    selected = {label: fields.get(label) for label in ("개요", "수행직무", "실시기관명")}
    for label in ("개요", "수행직무"):
        if selected[label] in {"", "내용없음", "해당없음", "-"}:
            selected[label] = None
        if selected[label] and len(selected[label]) > 5000:
            raise ValueError(f"Unusually long Q-Net {label}: {row['id']}")
    if (row["managing_body"] and selected["실시기관명"]
            and selected["실시기관명"] != row["managing_body"]):
        raise ValueError(f"Q-Net institution differs from official CSV: {row['id']}: {selected['실시기관명']}")
    if title_mismatches:
        finding = "source_title_mismatch"
    elif selected["개요"] or selected["수행직무"]:
        finding = "official_description_available"
    elif fields:
        finding = "no_description_fields"
    else:
        finding = "no_basic_information"
    return {
        "id": row["id"], "name": row["name"], "grade": row["grade"],
        "catalog_source_id": row["source_id"],
        "catalog_managing_body": row["managing_body"],
        "qnet_code": row["qnet_code"], "source_url": source_url(row["qnet_code"]),
        "source_raw_path": str(path.relative_to(ROOT)).replace("\\", "/"),
        "source_sha256": hashlib.sha256(content).hexdigest(),
        "source_overview": selected["개요"],
        "source_job_duties": selected["수행직무"],
        "source_issuer": selected["실시기관명"],
        "field_titles": list(fields), "source_title_mismatches": title_mismatches,
        "finding": finding,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collect", action="store_true")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.collect and args.apply:
        parser.error("collect and apply are separate stages")
    rows = targets()
    RAW.mkdir(parents=True, exist_ok=True)
    if args.collect:
        with ThreadPoolExecutor(max_workers=4) as pool:
            lengths = list(pool.map(collect_one, rows))
        print(json.dumps({"collected": len(lengths), "bytes": sum(size for _, size in lengths)}, ensure_ascii=False))
        return
    report = {
        "checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "scope": "blank-overview national-technical qualifications with exact Q-Net code",
        "rows": [extract(row) for row in rows],
        "applied": False,
    }
    reviewed = json.loads(REVIEWED.read_text(encoding="utf-8"))
    fillable = {row["name"] for row in report["rows"]
                if row["finding"] == "official_description_available"}
    if set(reviewed) != fillable:
        raise ValueError(f"Reviewed summary names differ from official source candidates: "
                         f"missing={fillable-set(reviewed)}, extra={set(reviewed)-fillable}")
    for row in report["rows"]:
        row["overview"] = reviewed.get(row["name"])
        if row["overview"] and (len(row["overview"]) < 15 or len(row["overview"]) > 100
                                or "·" in row["overview"] or "'" in row["overview"]):
            raise ValueError(f"Unreviewed summary format: {row['id']}")
    report["reviewed_summaries_sha256"] = hashlib.sha256(REVIEWED.read_bytes()).hexdigest()
    report["counts"] = dict(Counter(row["finding"] for row in report["rows"]))
    if args.apply:
        previous = json.loads(AUDIT.read_text(encoding="utf-8"))
        for key in ("rows", "reviewed_summaries_sha256", "counts"):
            if previous.get(key) != report[key]:
                raise ValueError(f"Official source or review changed since audit: {key}")
        fills = [row for row in report["rows"] if row["overview"]]
        with sqlite3.connect(DB, timeout=30) as db:
            db.execute("PRAGMA busy_timeout=30000")
            db.execute("BEGIN IMMEDIATE")
            for row in fills:
                exact = db.execute("""
                    SELECT q.id,q.name,q.family,q.grade,q.managing_body,q.overview,
                           q.source_id,m.qnet_code,m.qnet_name,m.qnet_qualgbcd
                      FROM qualification q JOIN qnet_catalog_map m
                        ON m.qualification_id=q.id WHERE q.id=?
                """, (row["id"],)).fetchone()
                expected = (row["id"], row["name"], "national_technical",
                            row["grade"], row["catalog_managing_body"], None,
                            row["catalog_source_id"], row["qnet_code"], row["name"], "T")
                if exact != expected:
                    raise ValueError(f"Catalog target changed: {row['id']}: {exact}")
                db.execute("UPDATE qualification SET overview=? WHERE id=?",
                           (row["overview"], row["id"]))
            db.commit()
        report["applied"] = True
        report["applied_count"] = len(fills)
    AUDIT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"checked": len(rows), "counts": report["counts"],
                      "applied": report["applied"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
