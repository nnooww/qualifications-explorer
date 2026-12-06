"""Read-only verification of ten high-volume PQI registrations without future exams.

The issuer's course catalog mixes multiple issuing bodies and identically named
credentials. An exam mode is not assigned without the exact registration number.
"""

from __future__ import annotations

import concurrent.futures
import gzip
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
RAW = ROOT / "raw" / "nile_ten_exact_20261206_private_next_batch"
PRIOR_CATEGORY_DIR = ROOT / "raw" / "private_top15_20261206_private_high_agent"
OUTPUT = ROOT / "audit_nile_ten_unverified_20261206_private_next_batch.json"
ISSUER = "한국자격검정진흥원"
CUTOFF = "2026-12-06"
IDS = (
    "P:2017-000963",
    "P:2016-003235",
    "P:2016-002551",
    "P:2016-002982",
    "P:2016-003205",
    "P:2017-000681",
    "P:2016-003203",
    "P:2016-002983",
    "P:2016-002984",
    "P:2016-002636",
)
COURSES_URL = "https://nile-edu.net/home/order/enroll.php?clc=00000"
NOTICES_URL = "https://nile-edu.net/home/customer/notice_list.php?board_key=0"


def sha256(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


def public_text(blob: bytes) -> str:
    return BeautifulSoup(blob, "html.parser").get_text(" ", strip=True)


def save_url(key: str, url: str, compress: bool = False) -> tuple[str, dict, bytes]:
    response = requests.get(url, timeout=45)
    response.raise_for_status()
    blob = response.content
    RAW.mkdir(parents=True, exist_ok=True)
    filename = key + (".html.gz" if compress else ".html")
    path = RAW / filename
    stored = gzip.compress(blob) if compress else blob
    path.write_bytes(stored)
    return key, {
        "url": url,
        "raw_path": path.relative_to(ROOT).as_posix(),
        "raw_sha256": sha256(stored),
        "response_sha256": sha256(blob),
        "http_status": response.status_code,
        "bytes": len(blob),
    }, blob


def exact_registration_in_text(registration: str, text: str) -> bool:
    year, serial = registration.split("-", 1)
    return bool(re.search(rf"(?<!\d){year}\s*-\s*{serial}(?!\d)", text))


def main() -> None:
    db = sqlite3.connect(f"file:{(ROOT / 'catalog.sqlite3').as_posix()}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    marks = ",".join("?" * len(IDS))
    rows = {
        row["id"]: dict(row)
        for row in db.execute(
            f"""SELECT q.id, q.name, q.grade, q.status, q.managing_body,
                       a.highest_grade_reported_count, a.detail_url,
                       a.grade_detail_json
                FROM qualification q
                JOIN private_acquisition_evidence a
                  ON a.qualification_id=q.id AND a.period_year=2025
                WHERE q.id IN ({marks})""",
            IDS,
        )
    }
    assert set(rows) == set(IDS)
    assert all(row["status"] == "등록완료" and row["managing_body"] == ISSUER for row in rows.values())
    assert all(row["highest_grade_reported_count"] > 1000 for row in rows.values())
    future_events = dict(
        db.execute(
            f"""SELECT qualification_id, COUNT(*) FROM exam_event
                WHERE qualification_id IN ({marks})
                  AND COALESCE(exam_end, exam_start) >= ?
                GROUP BY qualification_id""",
            (*IDS, CUTOFF),
        ).fetchall()
    )
    assert not future_events, future_events

    sources = {
        "issuer_course_index": (COURSES_URL, True),
        "issuer_notice_board": (NOTICES_URL, False),
    }
    for qid, row in rows.items():
        sources[qid] = (row["detail_url"], False)
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        fetched = dict(
            (key, (meta, blob))
            for key, meta, blob in pool.map(
                lambda item: save_url(item[0].replace("P:", "P_"), item[1][0], item[1][1]),
                sources.items(),
            )
        )

    # map() returns filename keys; retain qualification identifiers below.
    index_meta, index_blob = fetched["issuer_course_index"]
    notice_meta, notice_blob = fetched["issuer_notice_board"]
    index_text = public_text(index_blob)
    notice_text = public_text(notice_blob)
    assert ISSUER in index_text and ISSUER in notice_text
    assert "공지사항 4건" in notice_text

    category_files = sorted(PRIOR_CATEGORY_DIR.glob("nile_category_*.html.gz"))
    assert len(category_files) == 23, len(category_files)
    category_texts = {
        path.name: public_text(gzip.decompress(path.read_bytes())) for path in category_files
    }
    checked = []
    for qid in IDS:
        row = rows[qid]
        registration = qid.removeprefix("P:")
        pqi_meta, pqi_blob = fetched[qid.replace("P:", "P_")]
        pqi_text = public_text(pqi_blob)
        assert exact_registration_in_text(registration, pqi_text)
        assert row["name"] in pqi_text and ISSUER in pqi_text
        assert f"{row['highest_grade_reported_count']:,}" in pqi_text
        soup = BeautifulSoup(pqi_blob, "html.parser")
        label = soup.find(string=lambda value: value and value.strip() == "검정시행일정")
        assert label is not None
        schedule_cell = label.find_next("td")
        assert schedule_cell is not None
        schedule_value = schedule_cell.get_text(" ", strip=True)
        assert not schedule_value, (qid, schedule_value)
        in_course_index = exact_registration_in_text(registration, index_text)
        category_hits = [
            name for name, text in category_texts.items()
            if exact_registration_in_text(registration, text)
        ]
        assert not in_course_index and not category_hits, (qid, category_hits)
        grade_detail = json.loads(row["grade_detail_json"])
        assert grade_detail["grade_max_2025"] == row["highest_grade_reported_count"]
        checked.append({
            "qualification_id": qid,
            "registration_number": registration,
            "name": row["name"],
            "registered_grades": row["grade"],
            "issuer": ISSUER,
            "pqi_2025_largest_single_grade_acquisitions": row["highest_grade_reported_count"],
            "pqi_2025_grade_rows": grade_detail["grade_rows"],
            "pqi_source": pqi_meta,
            "pqi_exam_schedule_field": schedule_value,
            "exact_registration_in_current_issuer_course_index": in_course_index,
            "exact_registration_in_23_linked_course_categories": bool(category_hits),
            "future_saved_exam_events": 0,
            "recommended_display_state": "아직 확인 못함",
            "finding": (
                "PQI verifies registration, issuer, and 2025 grade acquisitions, but its "
                "exam schedule field is blank. The current issuer course index and 23 linked "
                "categories do not list this exact registration. The issuer FAQ's individually "
                "timed online exam rule cannot be applied without an exact course match. "
                "No 2027 exam date has been verified."
            ),
        })

    audit = {
        "checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "scope": "Ten same-issuer high-annual private registrations without saved future exams",
        "checked_count": len(checked),
        "new_importable_exam_events": 0,
        "shared_db_modified": False,
        "issuer_course_index": index_meta,
        "issuer_notice_board": notice_meta,
        "prior_same_day_category_source": {
            "audit": "audit_private_top15_no_future_20261206_private_high_agent.json",
            "category_count": len(category_files),
            "category_raw_files": [path.relative_to(ROOT).as_posix() for path in category_files],
        },
        "threshold_limit": (
            "The PQI figures are issuer-entered 2025 grade acquisitions. This audit does "
            "not substitute them for an officially stated cumulative acquirer count."
        ),
        "qualification_findings": checked,
    }
    OUTPUT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "audit": OUTPUT.name,
        "checked": len(checked),
        "new_events": 0,
        "raw_sources": len(sources),
        "shared_db_modified": False,
    }, ensure_ascii=True))


if __name__ == "__main__":
    main()
