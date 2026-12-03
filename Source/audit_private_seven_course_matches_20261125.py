"""Match the training site's live course pages to current PQI registrations."""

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
URL = "https://www.pqi.kr/application/lecturelist"
OUTPUT = ROOT / "audit_private_seven_course_matches_20261125.json"


def inspect(url: str) -> dict:
    try:
        response = requests.get(url, timeout=25)
        response.raise_for_status()
        raw = response.content
        text = " ".join(BeautifulSoup(raw, "html.parser").get_text(" ", strip=True).split())
        registration = re.search(r"자격등록번호\s*(20\d{2}-\d{4,6})", text)
        result = {
            "url": url,
            "registration_number": registration.group(1) if registration else None,
            "sha256": hashlib.sha256(raw).hexdigest(),
            "bytes": len(raw),
            "on_demand_phrase": "진도율 60% 이상 시험응시" in text,
            "exam_date_found": bool(re.search(r"(?:시험일|검정일|시험일자)\s*:?\s*202[67][.\-/ ]+\d{1,2}[.\-/ ]+\d{1,2}", text)),
            "raw": raw,
        }
        return result
    except requests.RequestException as error:
        return {"url": url, "error": str(error)[:240]}


def main() -> None:
    index_response = requests.get(URL, timeout=25)
    index_response.raise_for_status()
    index_raw = index_response.content
    index_path = ROOT / "raw/private_seven_pqi_training_index_20261125.html"
    index_path.write_bytes(index_raw)
    soup = BeautifulSoup(index_raw, "html.parser")
    urls = sorted({"https://www.pqi.kr" + anchor["href"].split("?")[0]
                   for anchor in soup.find_all("a", href=True)
                   if anchor["href"].startswith("/license/license_")})
    with sqlite3.connect(ROOT / "catalog.sqlite3") as connection:
        rows = connection.execute(
            "SELECT id, name, registration_number FROM qualification "
            "WHERE family='private' AND status='등록완료' AND managing_body=?",
            ("한국직업능력진흥원 주식회사",),
        ).fetchall()
    current = {row[2]: {"id": row[0], "name": row[1]} for row in rows}
    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(inspect, urls))
    matches = []
    for result in results:
        registration = result.get("registration_number")
        if registration not in current:
            result.pop("raw", None)
            continue
        raw = result.pop("raw")
        course_slug = result["url"].rsplit("/", 1)[-1]
        path = ROOT / "raw" / f"private_seven_pqi_training_{registration}_{course_slug}_20261125.html"
        path.write_bytes(raw)
        matches.append({**result, **current[registration],
                        "raw_path": str(path.relative_to(ROOT)).replace("\\", "/")})
    report = {
        "checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "issuer": "한국직업능력진흥원 주식회사",
        "current_catalog_count": len(current),
        "training_site_index": {"url": URL,
                                "raw_path": str(index_path.relative_to(ROOT)).replace("\\", "/"),
                                "sha256": hashlib.sha256(index_raw).hexdigest()},
        "course_pages_examined": len(urls),
        "course_pages_failed": [result for result in results if result.get("error")],
        "exact_registration_matches": matches,
        "matched_count": len({match["registration_number"] for match in matches}),
        "note": "The site's rolling 6-week course window is not an examination date. Only exact PQI registration matches are linked.",
    }
    OUTPUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"pages": len(urls), "matches": report["matched_count"],
                      "failed": len(report["course_pages_failed"]),
                      "on_demand_matches": sum(1 for x in matches if x["on_demand_phrase"]),
                      "exam_date_pages": sum(1 for x in matches if x["exam_date_found"])},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
