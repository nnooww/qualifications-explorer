"""Read-only recheck of ten popular private credentials with no future exam.

Only an exact registration, issuer, grade and published future exam would support
an event import. Training dates, sample resume dates and other issuers are barred.
"""

from __future__ import annotations

import concurrent.futures
import hashlib
import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw" / "coffee_ten_no_future_20261206_private_next_batch"
OUTPUT = ROOT / "audit_coffee_ten_no_future_20261206_private_next_batch.json"
CUTOFF = "2026-12-06"
IDS = (
    "P:2017-001363",
    "P:2017-002046",
    "P:2017-002047",
    "P:2017-001364",
    "P:2025-006458",
    "P:2017-003336",
    "P:2021-004248",
    "P:2013-0972",
    "P:2015-000456",
    "P:2024-004478",
)
OPERATOR_COURSES = {
    "P:2017-001363": "https://www.korea-edu.net/home/curriculum/info.php?item=390",
    "P:2017-002046": "https://www.korea-edu.net/home/curriculum/info.php?item=463",
    "P:2017-002047": "https://www.korea-edu.net/home/curriculum/info.php?item=464",
    "P:2025-006458": "https://www.korea-edu.net/home/curriculum/info.php?item=846",
    "P:2017-003336": "https://www.korea-edu.net/home/curriculum/info.php?item=519",
}
ICBA_CALENDAR = "http://www.icba.co.kr/default/mp3/mp3_sub2.php?com_schedule_year=2027&com_schedule_month={month}&sub=02"
KOFA_NOTICE = "http://kofa.co.kr/php/board.php?board=notice"
KOFA_CERTS = "http://kofa.co.kr/php/sub0201.htm"


def exact_registration(registration: str, text: str) -> bool:
    year, serial = registration.split("-", 1)
    return bool(re.search(rf"(?<!\d){year}\s*-\s*{serial}(?!\d)", text))


def text_of(blob: bytes, encoding: str | None = None) -> str:
    html = blob.decode(encoding, errors="replace") if encoding else blob
    return BeautifulSoup(html, "html.parser").get_text(" ", strip=True)


def fetch(item: tuple[str, str]) -> tuple[str, dict, bytes]:
    key, url = item
    response = requests.get(url, timeout=35)
    response.raise_for_status()
    blob = response.content
    RAW.mkdir(parents=True, exist_ok=True)
    path = RAW / f"{key}.html"
    path.write_bytes(blob)
    return key, {
        "url": response.url,
        "raw_path": path.relative_to(ROOT).as_posix(),
        "sha256": hashlib.sha256(blob).hexdigest(),
        "bytes": len(blob),
        "http_status": response.status_code,
    }, blob


def main() -> None:
    db = sqlite3.connect(f"file:{(ROOT / 'catalog.sqlite3').as_posix()}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    placeholders = ",".join("?" * len(IDS))
    rows = {
        row["id"]: dict(row)
        for row in db.execute(
            f"""SELECT q.id, q.name, q.grade, q.managing_body, q.status,
                       a.highest_grade_reported_count, a.detail_url
                FROM qualification q
                JOIN private_acquisition_evidence a
                  ON a.qualification_id=q.id AND a.period_year=2025
                WHERE q.id IN ({placeholders})""",
            IDS,
        )
    }
    assert set(rows) == set(IDS)
    assert all(row["status"] == "등록완료" and row["highest_grade_reported_count"] > 1000 for row in rows.values())
    assert not db.execute(
        f"""SELECT 1 FROM exam_event WHERE qualification_id IN ({placeholders})
            AND COALESCE(exam_end,exam_start)>=? LIMIT 1""",
        (*IDS, CUTOFF),
    ).fetchone()

    urls = {f"pqi_{qid[2:].replace('-', '_')}": row["detail_url"] for qid, row in rows.items()}
    urls.update({f"operator_{qid[2:].replace('-', '_')}": url for qid, url in OPERATOR_COURSES.items()})
    urls.update({f"icba_2027_{month:02d}": ICBA_CALENDAR.format(month=month) for month in range(1, 13)})
    urls.update({"kofa_notice": KOFA_NOTICE, "kofa_certifications": KOFA_CERTS})
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        fetched = {key: (meta, blob) for key, meta, blob in pool.map(fetch, urls.items())}

    for qid, row in rows.items():
        key = f"pqi_{qid[2:].replace('-', '_')}"
        pqi = text_of(fetched[key][1])
        assert exact_registration(qid[2:], pqi), qid
        assert row["name"] in pqi and row["managing_body"] in pqi, qid
        assert f"{row['highest_grade_reported_count']:,}" in pqi, qid
        soup = BeautifulSoup(fetched[key][1], "html.parser")
        label = soup.find(string=lambda value: value and value.strip() == "검정시행일정")
        assert label is not None and label.find_next("td") is not None, qid
        assert not label.find_next("td").get_text(" ", strip=True), qid

    operator_results = {}
    for qid in OPERATOR_COURSES:
        key = f"operator_{qid[2:].replace('-', '_')}"
        body = text_of(fetched[key][1])
        assert exact_registration(qid[2:], body), qid
        assert rows[qid]["managing_body"] in body, qid
        assert re.search(r"온라인\s*시험", body), qid
        operator_results[qid] = fetched[key][0]

    empty_months = []
    for month in range(1, 13):
        key = f"icba_2027_{month:02d}"
        html = fetched[key][1].decode("euc-kr", errors="replace")
        schedule = BeautifulSoup(html, "html.parser").select_one(".np_schedule")
        assert schedule is not None, key
        links = [a.get("href", "") for a in schedule.find_all("a")]
        assert len(links) == 2 and all("com_schedule_month=" in link for link in links), key
        empty_months.append(f"2027-{month:02d}")

    kofa = text_of(fetched["kofa_notice"][1], "euc-kr")
    assert "26-CBS-63" in kofa and "2026.12.4" in kofa and "2026-12-02" in kofa
    assert "커피바리스타" in text_of(fetched["kofa_certifications"][1], "euc-kr")

    results = []
    for qid in IDS:
        row = rows[qid]
        meta = fetched[f"pqi_{qid[2:].replace('-', '_')}"][0]
        if qid in OPERATOR_COURSES:
            status = "과정별 온라인 시험"
            finding = "Exact-registration training operator describes a candidate-paced online exam, not a shared published exam day. The operator is distinct from the PQI issuer."
            other_source = operator_results[qid]
        elif qid == "P:2021-004248":
            status = "일정 공개 안됨"
            finding = "Issuer's 12 monthly 2027 calendars contain navigation only, with no exam entry. Stale 2020/2021 notices are excluded."
            other_source = {"calendar_months": empty_months}
        elif qid == "P:2013-0972":
            status = "일정 공개 안됨"
            finding = "Issuer notice board's latest matching exam was 2026-12-04, already past; no future matching round on the checked current notice page."
            other_source = fetched["kofa_notice"][0]
        else:
            status = "아직 확인 못함"
            finding = "PQI verifies identity but does not publish an exam date. No current exact-issuer, exact-registration future round was verified."
            other_source = None
        results.append({
            "qualification_id": qid,
            "name": row["name"],
            "registration_number": qid[2:],
            "issuer": row["managing_body"],
            "registered_grades": row["grade"],
            "pqi_2025_largest_single_grade_acquisitions": row["highest_grade_reported_count"],
            "pqi_source": meta,
            "pqi_exam_schedule_field": "",
            "other_source": other_source,
            "recommended_display_state": status,
            "future_importable_exam_events": 0,
            "finding": finding,
        })

    audit = {
        "checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "scope": "Ten popular private qualifications across five issuers, without saved future exams",
        "checked_count": len(results),
        "new_importable_exam_events": 0,
        "shared_db_modified": False,
        "threshold_limit": "2025 PQI grade acquisitions are not an officially stated cumulative acquirer count; no annual figure is substituted for the user's cumulative threshold.",
        "icba_2027_months_checked": empty_months,
        "icba_2027_calendar_sources": [fetched[f"icba_2027_{month:02d}"][0] for month in range(1, 13)],
        "kofa_certification_source": fetched["kofa_certifications"][0],
        "world_coffee_issuer_access_note": "PQI lists cbak.co.kr for P:2015-000456. The similarly named cbaw.co.kr is another registration and is excluded; prior same-day audit reports cbak.co.kr unresolved.",
        "safety_care_issuer_access_note": "PQI lists no homepage for P:2024-004478, so same-name courses from other issuers are excluded.",
        "qualification_findings": results,
    }
    OUTPUT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"audit": OUTPUT.name, "checked": len(results), "raw_sources": len(urls), "new_events": 0}, ensure_ascii=True))


if __name__ == "__main__":
    main()
