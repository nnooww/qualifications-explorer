"""Verify current Ko-VEA course pages by exact PQI registration number."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
INDEX_URL = "https://www.ko-vea.com/homeServer/getSbjList2.asp"
OUTPUT = ROOT / "audit_private_seven_kovea_courses_20261125.json"


def inspect(item: dict) -> dict:
    url = "https://www.ko-vea.com/new/sub/curri_item.asp?lec_open_no=" + item["lec_open_no"]
    try:
        response = requests.get(url, timeout=25)
        response.raise_for_status()
        raw = response.content
        text = " ".join(BeautifulSoup(raw, "html.parser").get_text(" ", strip=True).split())
        registration = item["reg_no"]
        path = ROOT / "raw" / f"private_seven_kovea_{registration}_20261125.html"
        path.write_bytes(raw)
        return {
            "registration_number": registration, "url": url,
            "course_name": item["lec_nm"],
            "course_request_period": item.get("req_dt"),
            "raw_path": str(path.relative_to(ROOT)).replace("\\", "/"),
            "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw),
            "registration_on_page": bool(re.search(r"등록번호\s*" + re.escape(registration), text)),
            "issuer_on_page": "발급기관 한국직업평가진흥협회" in text,
            "online_exam_on_page": "온라인시험 합격 후 자격증 발급 가능 기간" in text,
            "exact_exam_date_on_page": bool(re.search(
                r"(?:시험일|검정일|시험일자)\s*:?\s*202[67][.\-/ ]+\d{1,2}[.\-/ ]+\d{1,2}", text)),
        }
    except requests.RequestException as error:
        return {"registration_number": item["reg_no"], "url": url,
                "status": "inaccessible", "error": str(error)[:240]}


def main() -> None:
    response = requests.get(INDEX_URL, timeout=25)
    response.raise_for_status()
    raw = response.content
    index_path = ROOT / "raw/private_seven_kovea_live_courses_20261125.json"
    index_path.write_bytes(raw)
    entries = response.json()["datalist"]
    with sqlite3.connect(ROOT / "catalog.sqlite3") as connection:
        rows = connection.execute(
            "SELECT id,name,registration_number FROM qualification "
            "WHERE family='private' AND status='등록완료' AND managing_body=?",
            ("한국직업평가진흥협회",)).fetchall()
    current = {row[2]: {"qualification_id": row[0], "qualification_name": row[1]} for row in rows}
    candidates = {item["reg_no"]: item for item in entries if item["reg_no"] in current}
    with ThreadPoolExecutor(max_workers=5) as pool:
        checked = sorted(pool.map(inspect, candidates.values()), key=lambda x: x["registration_number"])
    for item in checked:
        item.update(current[item["registration_number"]])
    report = {
        "checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "issuer": "한국직업평가진흥협회",
        "current_catalog_count": len(current),
        "live_course_index": {"url": INDEX_URL,
                              "raw_path": str(index_path.relative_to(ROOT)).replace("\\", "/"),
                              "sha256": hashlib.sha256(raw).hexdigest(), "courses": len(entries)},
        "exact_registration_candidates": len(candidates),
        "courses": checked,
        "verified_count": sum(1 for x in checked if x.get("registration_on_page") and x.get("issuer_on_page")),
        "online_exam_count": sum(1 for x in checked if x.get("online_exam_on_page")),
        "exact_exam_date_count": sum(1 for x in checked if x.get("exact_exam_date_on_page")),
        "failed_count": sum(1 for x in checked if x.get("status") == "inaccessible"),
        "note": "req_dt is a rolling course registration period, never imported as an exam date.",
    }
    OUTPUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"candidates": len(candidates), "verified": report["verified_count"],
                      "online_exam": report["online_exam_count"],
                      "exact_exam_dates": report["exact_exam_date_count"],
                      "failed": report["failed_count"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
