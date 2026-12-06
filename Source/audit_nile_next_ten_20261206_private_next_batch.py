"""Read-only exact-registration check of ten more high-volume private credentials."""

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
RAW = ROOT / "raw" / "nile_next_ten_20261206_private_next_batch"
PRIOR_CATEGORIES = ROOT / "raw" / "private_top15_20261206_private_high_agent"
OUTPUT = ROOT / "audit_nile_next_ten_20261206_private_next_batch.json"
ISSUER = "한국자격검정진흥원"
IDS = (
    "P:2019-002049", "P:2016-003209", "P:2016-003206", "P:2016-003204",
    "P:2016-003234", "P:2016-003207", "P:2016-003208", "P:2016-003237",
    "P:2016-003210", "P:2016-002635",
)
COURSES = {
    "P:2019-002049": "https://nile-edu.net/home/curriculum/info.php?item=612",
    "P:2016-003204": "https://nile-edu.net/home/curriculum/info.php?item=670",
}
INDEX = "https://nile-edu.net/home/order/enroll.php?clc=00000"
NOTICES = "https://nile-edu.net/home/customer/notice_list.php?board_key=0"


def text_of(blob: bytes) -> str:
    return BeautifulSoup(blob, "html.parser").get_text(" ", strip=True)


def has_registration(text: str, registration: str) -> bool:
    year, serial = registration.split("-")
    return bool(re.search(rf"(?<!\d){year}\s*-\s*{serial}(?!\d)", text))


def fetch(item: tuple[str, str]) -> tuple[str, dict, bytes]:
    key, url = item
    response = requests.get(url, timeout=40)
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
    marks = ",".join("?" * len(IDS))
    rows = {
        row["id"]: dict(row)
        for row in db.execute(
            f"""SELECT q.id, q.name, q.grade, q.managing_body, q.status,
                       a.highest_grade_reported_count, a.detail_url
                FROM qualification q JOIN private_acquisition_evidence a
                  ON a.qualification_id=q.id AND a.period_year=2025
                WHERE q.id IN ({marks})""",
            IDS,
        )
    }
    assert set(rows) == set(IDS)
    assert all(row["status"] == "등록완료" and row["managing_body"] == ISSUER for row in rows.values())
    assert all(row["highest_grade_reported_count"] > 1000 for row in rows.values())
    assert not db.execute(
        f"""SELECT 1 FROM exam_event WHERE qualification_id IN ({marks})
            AND COALESCE(exam_end,exam_start)>='2026-12-06' LIMIT 1""",
        IDS,
    ).fetchone()

    sources = {f"pqi_{qid[2:].replace('-', '_')}": row["detail_url"] for qid, row in rows.items()}
    sources.update({f"course_{qid[2:].replace('-', '_')}": url for qid, url in COURSES.items()})
    sources.update({"issuer_index": INDEX, "issuer_notices": NOTICES})
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        fetched = {key: (meta, blob) for key, meta, blob in pool.map(fetch, sources.items())}

    index_text = text_of(fetched["issuer_index"][1])
    notice_text = text_of(fetched["issuer_notices"][1])
    assert ISSUER in index_text and ISSUER in notice_text
    assert "공지사항 4건" in notice_text
    category_paths = sorted(PRIOR_CATEGORIES.glob("nile_category_*.html.gz"))
    assert len(category_paths) == 23
    category_texts = [text_of(gzip.decompress(path.read_bytes())) for path in category_paths]

    findings = []
    for qid in IDS:
        row = rows[qid]
        reg = qid[2:]
        key = f"pqi_{reg.replace('-', '_')}"
        pqi_meta, pqi_blob = fetched[key]
        pqi_text = text_of(pqi_blob)
        assert has_registration(pqi_text, reg) and row["name"] in pqi_text and ISSUER in pqi_text
        assert f"{row['highest_grade_reported_count']:,}" in pqi_text
        label = BeautifulSoup(pqi_blob, "html.parser").find(
            string=lambda value: value and value.strip() == "검정시행일정"
        )
        assert label is not None and label.find_next("td") is not None
        assert not label.find_next("td").get_text(" ", strip=True)
        index_match = has_registration(index_text, reg)
        category_matches = sum(has_registration(text, reg) for text in category_texts)
        if qid in COURSES:
            course_key = f"course_{reg.replace('-', '_')}"
            course_meta, course_blob = fetched[course_key]
            course_text = text_of(course_blob)
            assert has_registration(course_text, reg) and ISSUER in course_text
            assert re.search(r"온라인\s*시험", course_text)
            assert category_matches >= 1
            status = "과정별 온라인 시험"
            finding = "The issuer currently lists this exact registration and offers a candidate-paced online exam, without a shared future exam day."
            course_source = course_meta
        else:
            assert not index_match and not category_matches
            status = "아직 확인 못함"
            finding = "PQI verifies the current registration, but neither the checked issuer course index nor its 23 linked category pages lists this exact registration. No date or exam mode can be assigned."
            course_source = None
        findings.append({
            "qualification_id": qid,
            "registration_number": reg,
            "name": row["name"],
            "issuer": ISSUER,
            "registered_grades": row["grade"],
            "pqi_2025_largest_single_grade_acquisitions": row["highest_grade_reported_count"],
            "pqi_source": pqi_meta,
            "pqi_exam_schedule_field": "",
            "exact_registration_in_issuer_course_index": index_match,
            "linked_category_matches": category_matches,
            "current_exact_course_source": course_source,
            "recommended_display_state": status,
            "future_importable_exam_events": 0,
            "finding": finding,
        })

    audit = {
        "checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "scope": "Ten distinct high-annual issuer-registered private credentials with no saved future exam",
        "checked_count": len(findings),
        "new_importable_exam_events": 0,
        "shared_db_modified": False,
        "threshold_limit": "PQI 2025 grade acquisitions prioritize review but do not replace an official cumulative acquirer count.",
        "issuer_index_source": fetched["issuer_index"][0],
        "issuer_notices_source": fetched["issuer_notices"][0],
        "prior_same_day_linked_category_count": len(category_paths),
        "prior_same_day_category_audit": "audit_private_top15_no_future_20261206_private_high_agent.json",
        "qualification_findings": findings,
    }
    OUTPUT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"audit": OUTPUT.name, "checked": len(findings), "raw_sources": len(sources), "future_events": 0}, ensure_ascii=True))


if __name__ == "__main__":
    main()
