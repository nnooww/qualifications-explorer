"""Audit the published 2027 KMAA bodypainting dates without importing them.

The user threshold is cumulative unique acquirers above 1,000. PQI reports
annual counts, which alone cannot prove that threshold for this registration.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw" / "kmaa_bodypainting_2027_qnet_next_batch"
AUDIT = ROOT / "audit_kmaa_bodypainting_threshold_20261206_qnet_next_batch.json"
QID = "P:2013-1509"
HASHES = {
    "calendar.html": "a0f7c4cd5216d26ec8393d24f9374563dc4451323b189e97d2c034fd53f0dbc3",
    "identity.html": "db4724e431379514a1f8076a6e7a52936fc51c984c06019b3016adab78789beb",
    "pqi.html": "ad32cb043e4a209afd7307128149a92f8dca5af1d524075ba36acf9e2c781f38",
}
URLS = {
    "calendar.html": "https://www.kmaa.or.kr/main/qexa/qexa1.php",
    "identity.html": "https://www.kmaa.or.kr/main/qexa/qexa11.php",
    "pqi.html": "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=9287",
}
EXAM_DATES = (
    "2027-01-09", "2027-03-13", "2027-05-08", "2027-07-03",
    "2027-08-21", "2027-10-30",
)
KST = timezone(timedelta(hours=9))


def pinned(name: str) -> BeautifulSoup:
    data = (RAW / name).read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if digest != HASHES[name]:
        raise ValueError(f"Source snapshot changed: {name} {digest}")
    return BeautifulSoup(data.decode("utf-8"), "html.parser")


def review() -> dict:
    calendar = pinned("calendar.html")
    identity = pinned("identity.html")
    pqi = pinned("pqi.html")

    heading = calendar.find(string=lambda value: bool(value and "방송분장사/무대분장사/바디페인팅" in value))
    if heading is None:
        raise ValueError("Bodypainting absent from the official 2027 calendar heading")
    table = next(table for table in calendar.find_all("table")
                 if "2급 무대분장사" in table.get_text(" ", strip=True))
    if table.find_previous(string=lambda value: bool(value and "방송분장사/무대분장사/바디페인팅" in value)) is None:
        raise ValueError("Calendar table has no matching bodypainting heading")
    calendar_text = table.get_text(" ", strip=True)
    for value in ("2027년 1월9일", "2027년 3월13일", "2027년 5월8일",
                  "2027년 7월3일", "2027년 8월21일", "2027년 10월30일"):
        if value not in calendar_text:
            raise ValueError(f"Published practical date absent: {value}")

    matching_rows = [tr.get_text(" ", strip=True) for tr in identity.find_all("tr")
                     if "바디페인팅" in tr.get_text(" ", strip=True)
                     and "2013-1509" in tr.get_text(" ", strip=True)]
    if len(matching_rows) != 1 or "1급" not in matching_rows[0]:
        raise ValueError("Issuer name, grade and registration did not match")

    registration = None
    for tr in pqi.select("table.gov_qul_info tr"):
        header = tr.find("th", string=lambda value: bool(value and value.strip() == "등록번호"))
        if header:
            registration = header.find_next_sibling("td").get_text(" ", strip=True)
            break
    if registration != "2013-1509":
        raise ValueError(f"PQI registration mismatch: {registration!r}")
    counts = []
    for tr in pqi.select("#grdStatTb tbody tr"):
        cells = [td.get_text(" ", strip=True) for td in tr.find_all("td", recursive=False)]
        if len(cells) == 7:
            counts.append({"year": int(cells[0]), "grade": cells[1],
                           "reported_acquirers": int(cells[5].replace(",", ""))})
    if len(counts) != 7 or {row["grade"] for row in counts} != {"1급"}:
        raise ValueError("Unexpected PQI annual-grade series")
    maximum = max(row["reported_acquirers"] for row in counts)
    series_sum = sum(row["reported_acquirers"] for row in counts)
    if maximum != 237 or series_sum != 1333:
        raise ValueError("PQI counts changed; reassess threshold")

    with sqlite3.connect(f"file:{(ROOT / 'catalog.sqlite3').as_posix()}?mode=ro", uri=True) as db:
        row = db.execute("SELECT name,grade,managing_body,status,registration_number "
                         "FROM qualification WHERE id=?", (QID,)).fetchone()
        if row != ("바디페인팅", "1급", "사단법인한국분장예술인협회", "등록완료", "2013-1509"):
            raise ValueError(f"Catalog identity changed: {row!r}")
        future_count = db.execute(
            "SELECT COUNT(*) FROM exam_event WHERE qualification_id=? AND exam_start>=?",
            (QID, datetime.now(KST).date().isoformat()),
        ).fetchone()[0]

    return {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "qualification_id": QID,
        "name": "바디페인팅",
        "grade": "1급",
        "issuer": "사단법인한국분장예술인협회",
        "registration_number": "2013-1509",
        "official_2027_practical_dates": list(EXAM_DATES),
        "pqi_annual_grade_counts": counts,
        "largest_single_grade_year_count": maximum,
        "sum_of_annual_counts_not_unique_people": series_sum,
        "official_unique_cumulative_acquirers": None,
        "over_1000_unique_cumulative_proven": False,
        "decision": "hold_schedule_until_official_unique_cumulative_count_is_verified",
        "existing_future_event_count": future_count,
        "imported_events": 0,
        "sources": {name: {
            "url": URLS[name], "raw_path": (RAW / name).relative_to(ROOT).as_posix(),
            "sha256": HASHES[name],
        } for name in HASHES},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    data = review()
    if args.verify:
        stored = json.loads(AUDIT.read_text(encoding="utf-8"))
        data.pop("checked_at_kst")
        stored.pop("checked_at_kst")
        if data != stored:
            raise ValueError("Stored audit differs from pinned sources or read-only catalog")
    else:
        AUDIT.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"verified": args.verify, "decision": data["decision"]}))


if __name__ == "__main__":
    main()
