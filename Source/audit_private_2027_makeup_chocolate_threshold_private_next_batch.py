"""Audit two issuers' 2027 private-exam calendars without importing events.

The project's private-qualification policy requires an official cumulative
acquirer count over 1,000, or a single grade's single-year count over 1,000
as a lower bound. Annual counts are deliberately never summed here.
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timezone, timedelta
from pathlib import Path

import requests
from bs4 import BeautifulSoup


BASE = Path(__file__).resolve().parent
RAW = BASE / "raw" / "private_2027_makeup_chocolate_threshold_private_next_batch"
OUT = BASE / "audit_private_2027_makeup_chocolate_threshold_private_next_batch.json"
PQI_IDS = json.loads((BASE / "pqi_detail_links.json").read_text(encoding="utf-8"))["by_qualification"]
KMAA_URL = "https://www.kmaa.or.kr/main/qexa/qexa1.php"
CHOCOLATE_URL = "http://m.koreachocolatier.or.kr/page/page7"
SCHEDULED_KMAA_IDS = [
    "P:2014-2045",  # 방송분장사 3, 2, 1급
    "P:2010-0402",  # 무대분장사 2급
    "P:2013-1508",  # 무대분장사 1급
    "P:2013-1509",  # 바디페인팅 1급
    "P:2015-000831",  # 뷰티스타일리스트 3급
    "P:2024-004960",  # 헤어스타일링 디렉터
    "P:2024-004961",  # 퍼스널컬러 컨설턴트
    "P:2024-005784",  # 아트마스크 디렉터
    "P:2024-005785",  # 뷰티에어브러쉬 디렉터
    "P:2024-005786",  # 뷰티일러스트 디렉터
]
CHOCOLATE_IDS = ["P:2013-2204", "P:2014-1820"]


def fetch(url: str) -> bytes:
    response = requests.get(url, timeout=25)
    response.raise_for_status()
    return response.content


def acquisition_rows(html: bytes) -> list[dict]:
    soup = BeautifulSoup(html.decode("utf-8", errors="replace"), "html.parser")
    for table in soup.find_all("table"):
        rows = [
            [cell.get_text(" ", strip=True) for cell in tr.find_all(["td", "th"])]
            for tr in table.find_all("tr")
        ]
        if not rows or rows[0][:2] != ["검정연도", "자격등급"]:
            continue
        output = []
        for cells in rows[1:]:
            if len(cells) < 6 or not cells[0].isdigit() or not cells[5].replace(",", "").isdigit():
                continue
            output.append(
                {"year": int(cells[0]), "grade": cells[1], "acquirers": int(cells[5].replace(",", ""))}
            )
        return output
    raise ValueError("PQI acquisition table not found")


def main() -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(f"file:{BASE / 'catalog.sqlite3'}?mode=ro", uri=True)
    issuers = {
        "KMAA": {"url": KMAA_URL, "ids": SCHEDULED_KMAA_IDS},
        "chocolatier_korea": {"url": CHOCOLATE_URL, "ids": CHOCOLATE_IDS},
    }
    for issuer, group in issuers.items():
        content = fetch(group["url"])
        (RAW / f"{issuer}_official_schedule.html").write_bytes(content)
        text = BeautifulSoup(content.decode("utf-8", errors="replace"), "html.parser").get_text(" ", strip=True)
        if "2027" not in text:
            raise AssertionError(f"2027 absent from {issuer} schedule")
        group["raw_file"] = str(RAW / f"{issuer}_official_schedule.html")
    kmaa_text = BeautifulSoup((RAW / "KMAA_official_schedule.html").read_text(encoding="utf-8"), "html.parser").get_text(" ", strip=True)
    if not re.search(r"2027\s*년\s*1\s*월\s*9\s*일", kmaa_text):
        raise AssertionError("KMAA first 2027 practical date missing")
    if "2013-2204" not in (RAW / "chocolatier_korea_official_schedule.html").read_text(encoding="utf-8"):
        raise AssertionError("Chocolate issuer registration missing")

    all_ids = SCHEDULED_KMAA_IDS + CHOCOLATE_IDS

    def check(qid: str) -> dict:
        row = db.execute(
            "SELECT name, grade, managing_body, status FROM qualification WHERE id=?", (qid,)
        ).fetchone()
        if row is None:
            raise AssertionError(f"Missing qualification {qid}")
        url = f"https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId={PQI_IDS[qid]}"
        content = fetch(url)
        raw_file = RAW / f"pqi_{qid[2:]}.html"
        raw_file.write_bytes(content)
        text = BeautifulSoup(content.decode("utf-8", errors="replace"), "html.parser").get_text(" ", strip=True)
        # PQI uses ordinary or non-breaking spaces around registration hyphens.
        number = qid[2:]
        part1, part2 = number.split("-", 1)
        if not re.search(rf"{part1}\s*-\s*{part2}", text):
            raise AssertionError(f"PQI registration mismatch: {qid}")
        records = acquisition_rows(content)
        best = max(records, key=lambda x: x["acquirers"], default=None)
        future_count = db.execute(
            "SELECT COUNT(*) FROM exam_event WHERE qualification_id=? AND exam_start>='2026-12-06'",
            (qid,),
        ).fetchone()[0]
        return {
            "qualification_id": qid,
            "qualification_name": row[0],
            "grade": row[1],
            "issuer": row[2],
            "catalog_status": row[3],
            "pqi_url": url,
            "pqi_raw_file": str(raw_file),
            "pqi_acquisition_rows": len(records),
            "largest_single_grade_single_year": best,
            "above_1000_proved_by_one_row": bool(best and best["acquirers"] > 1000),
            "saved_future_exam_events": future_count,
        }

    qualifications = [check(qid) for qid in all_ids]
    eligible_unsaved = [
        item for item in qualifications
        if item["above_1000_proved_by_one_row"] and item["saved_future_exam_events"] == 0
    ]
    if eligible_unsaved:
        raise AssertionError(f"Importable candidates need further review: {eligible_unsaved}")
    report = {
        "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(),
        "policy": "No annual-count summation; one grade in one year must exceed 1,000 if lifetime official count is unavailable.",
        "issuers": issuers,
        "qualifications": qualifications,
        "eligible_unsaved_2027_candidates": eligible_unsaved,
        "decision": "No importer: the sole threshold-qualified KMAA registration already has six future events; all other KMAA registrations and both chocolatier registrations lack threshold proof.",
        "chocolate_69th_round_note": "The issuer lists a 2026-12-05 written exam and 2027-01-07 (chocolate sommelier), 2027-01-08 to 09 (chocolatier) practical exams; these exact dates are withheld solely because the acquirer threshold is unproved.",
    }
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(OUT)
    for item in qualifications:
        print(item["qualification_id"], item["largest_single_grade_single_year"], item["saved_future_exam_events"])


if __name__ == "__main__":
    main()
