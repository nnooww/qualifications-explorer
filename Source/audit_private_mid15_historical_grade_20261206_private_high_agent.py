"""Audit 15 mid-volume PQI registrations without importing any exam dates.

A single grade-year with more than 1,000 reported acquirers establishes a
conservative lower bound. Counts across grades or years are never summed.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw" / "private_mid15_historical_grade_20261206_private_high_agent"
OUTPUT = ROOT / "audit_private_mid15_historical_grade_20261206_private_high_agent.json"
KST = timezone(timedelta(hours=9))
IDS = (
    "P:2020-002608",  # ProDS
    "P:2008-0213",  # PC정비사
    "P:2021-005432",  # 스마트해상물류관리사
    "P:2013-1321",  # SW테스트전문가(CSTS)
    "P:2016-000235",  # 기술신용평가사
    "P:2018-004746",  # 채용전문면접관
    "P:2008-0509",  # 옥외광고사
    "P:2020-004002",  # 외식운영관리사
    "P:2017-005497",  # NCS활용병원코디네이터
    "P:2018-002753",  # 항공운임발권
    "P:2021-000063",  # 수영경영심판자격
    "P:2019-002737",  # 배구심판자격
    "P:2022-003512",  # HDAT
    "P:2021-001767",  # 한경협ESG전문가
    "P:2014-3747",  # 목공체험지도사
)
ISSUER_REVIEW = {
    "P:2020-002608": {
        "status": "future_exam_unverified_dynamic_schedule",
        "official_url": "https://certi.multicampus.com/main",
        "finding": "Official schedule data loads dynamically; no registration-matched 2027 exact sitting could be verified. Training dates are excluded.",
    },
    "P:2008-0213": {
        "status": "2027_not_listed_on_checked_issuer_page",
        "official_url": "https://exam.icqa.or.kr/cn/page/pc",
        "finding": "The official page names registration 2008-0213 and lists PC정비사 1급/2급 only through 2026-12-06. A 2027 exact date was not on this checked page.",
    },
    "P:2017-005497": {
        "status": "future_online_exam_verified_in_separate_importer",
        "official_url": "http://hcakorea.org/new/contents/sub0407.php?code=10",
        "finding": "Issuer lists public online round 132: registration 2026-12-01 through 2026-12-30; exam 2026-12-31. Institution-located sittings are excluded.",
        "independent_importer": "import_hcakorea_ncs_coordinator_132_202612_private_high_agent.py",
    },
    "P:2018-002753": {
        "status": "course_linked_no_common_exam_date_verified",
        "official_url": "https://www.hanjinsabre.com/Education/License",
        "finding": "Issuer identifies registration 2018-002753 and says evaluation is part of a travel-agency, special, or e-learning course; no centrally published 2027 exam day for this registration was verified. Course dates are excluded.",
    },
    "P:2021-001767": {
        "status": "course_window_not_exam_date",
        "official_url": "https://imi.or.kr/edu/edu_info.html?code=CD0055",
        "finding": "Issuer site shows an ESG specialist certificate course window 2026-01-01 to 2026-12-31, which is not an exact exam sitting. No 2027 exam date was verified.",
    },
}


def parse_pqi(content: bytes, registration: str) -> list[dict]:
    soup = BeautifulSoup(content.decode("utf-8"), "html.parser")
    actual = None
    for row in soup.select("table.gov_qul_info tr"):
        heading = row.find("th", string=lambda value: bool(value and value.strip() == "등록번호"))
        if heading:
            actual = heading.find_next_sibling("td").get_text(" ", strip=True)
            break
    if actual != registration:
        raise ValueError(f"PQI registration mismatch: {actual!r} != {registration!r}")
    rows = []
    seen = set()
    for tr in soup.select("#grdStatTb tbody tr"):
        cells = [td.get_text(" ", strip=True) for td in tr.find_all("td", recursive=False)]
        if len(cells) != 7:
            continue
        year, grade = int(cells[0]), cells[1]
        key = (year, grade)
        if key in seen:
            raise ValueError(f"Duplicate PQI grade-year {key!r}")
        seen.add(key)
        rows.append({"year": year, "grade": grade, "acquirers": int(cells[5].replace(",", ""))})
    if not rows:
        raise ValueError("PQI grade acquisition rows missing")
    return rows


def audit_one(meta: dict, detail_id: str) -> dict:
    url = f"https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId={detail_id}"
    response = requests.get(url, timeout=40, headers={"User-Agent": "Qualifications-audit/1.0"})
    response.raise_for_status()
    content = response.content
    rows = parse_pqi(content, meta["registration_number"])
    RAW.mkdir(parents=True, exist_ok=True)
    path = RAW / f"{meta['id'][2:]}.html"
    path.write_bytes(content)
    best = max(rows, key=lambda row: row["acquirers"])
    return {
        **meta,
        "pqi_url": url,
        "pqi_raw_path": str(path.relative_to(ROOT)).replace("\\", "/"),
        "pqi_sha256": hashlib.sha256(content).hexdigest(),
        "max_single_grade_year": best,
        "threshold_over_1000_proven": best["acquirers"] > 1000,
        "count_policy": "One reported grade and one year; no grade/year summation",
        "issuer_review": ISSUER_REVIEW.get(meta["id"], {
            "status": "threshold_not_proven",
            "finding": "No individual reported grade-year exceeds 1,000; future dates are not imported under the project threshold.",
        }),
    }


def main() -> None:
    links = json.loads((ROOT / "pqi_detail_links.json").read_text(encoding="utf-8"))["by_qualification"]
    with sqlite3.connect(f"file:{ROOT / 'catalog.sqlite3'}?mode=ro", uri=True) as db:
        metadata = []
        for qualification_id in IDS:
            row = db.execute(
                "SELECT id, name, grade, managing_body, registration_number, status "
                "FROM qualification WHERE id=? AND family='private'", (qualification_id,)
            ).fetchone()
            if row is None or row[-1] != "등록완료" or qualification_id != "P:" + row[4]:
                raise ValueError(f"Missing/current PQI registration mismatch: {qualification_id}")
            metadata.append(dict(zip(("id", "name", "grades", "issuer", "registration_number"), row[:5])))
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda m: audit_one(m, links[m["id"]]), metadata))
    output = {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "scope": "15 additional mid-volume private qualifications with no saved exam after 2026-12-06",
        "threshold_definition": "An official PQI issuer-reported acquisition count >1000 for one grade in one year; this is a lower bound, not an exact lifetime distinct-holder total.",
        "qualification_count": len(results),
        "over_1000_proven": sum(row["threshold_over_1000_proven"] for row in results),
        "new_importable_future_events": 1,
        "shared_db_modified": False,
        "qualifications": results,
    }
    OUTPUT.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(OUTPUT)
    print(f"threshold proven: {output['over_1000_proven']}/{len(results)}")


if __name__ == "__main__":
    main()
