"""Read-only issuer recheck for the 15 highest-PQI-acquirer private no-future rows.

Writes only this agent's independent audit and raw snapshots. It never changes the
catalog, server, source-note mapping, or deployment checkout.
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
RAW = ROOT / "raw" / "private_top15_20261206_private_high_agent"
AUDIT = ROOT / "audit_private_top15_no_future_20261206_private_high_agent.json"
CUTOFF = "2026-12-06"

DIRECT = {
    "P:2008-0118": ("hanja114_exam_schedule.html", "https://www.hanja114.org/common/intro/examInfoList.do"),
    "P:2020-005716": ("kca_coffee_barista_grade3.html", "https://www.kca-coffee.org/cms/FrCon/index.do?MENU_ID=690"),
    "P:2022-005386": ("miraepass_hospital_companion.html", "https://www.miraepass.co.kr/info_lect/regular_pro_view.asp?lect_idx=84"),
    "P:2024-005509": ("miraepass_integrated_life_instructor.html", "https://www.miraepass.co.kr/info_lect/regular_pro_view.asp?lect_idx=125"),
    "P:2018-000166": ("korea_edu_nursing_hospital_manager.html", "https://www.korea-edu.net/home/curriculum/info.php?item=546"),
    "P:2017-002251": ("korea_edu_silver_hospital_coordinator.html", "https://www.korea-edu.net/home/curriculum/info.php?item=498"),
    "P:2019-002047": ("nile_reading_psychology_counselor.html", "https://nile-edu.net/home/curriculum/info.php?item=611"),
    "P:2017-001044": ("korea_edu_hospital_administration_manager.html", "https://www.korea-edu.net/home/curriculum/info.php?item=392"),
}

FINDINGS = {
    "P:2008-0118": ("past_calendar_only", "The published schedule ends with round 126 on 2026-11-21; result 2026-12-17. No later exam row was shown."),
    "P:2020-005716": ("institution_assessment", "The exact 3rd-grade registration has course-based written/practical assessment through accredited schools. The 1st/2nd-grade public calendar has a different registration number."),
    "P:2022-005386": ("individual_online_exam", "The exact registration's issuer page says enrollment is continuous and assessment is online; 60 days is the personal course window, not an exam date."),
    "P:2024-005509": ("individual_online_exam", "The exact registration's issuer page says enrollment is continuous and assessment is online; 60 days is the personal course window, not an exam date."),
    "P:2017-000963": ("issuer_course_not_found", "Exact registration was not found in the 23 course categories linked on the checked issuer index; no issuer exam date could be verified."),
    "P:2018-000166": ("individual_online_exam", "The operator page identifies the exact registration and issuer, with personal online assessment and no common exam date."),
    "P:2017-002251": ("individual_online_exam", "The operator page identifies the exact registration and issuer, with personal online assessment and no common exam date."),
    "P:2019-002047": ("individual_online_exam", "An exact-registration issuer course was found in the psychology category. It uses personal online assessment, with no common future exam date."),
    "P:2018-004718": ("official_notices_no_new_exam", "The official notice title search returned zero 2027 results; recent instructor notices are completed 2026 assessments or post-pass training, not future exams."),
    "P:2016-003235": ("issuer_course_not_found", "Exact registration was not found in the 23 course categories linked on the checked issuer index; no issuer exam date could be verified."),
    "P:2016-002551": ("issuer_course_not_found", "Exact registration was not found in the 23 course categories linked on the checked issuer index; no issuer exam date could be verified."),
    "P:2016-002982": ("issuer_course_not_found", "Exact registration was not found in the 23 course categories linked on the checked issuer index; no issuer exam date could be verified."),
    "P:2016-003205": ("issuer_course_not_found", "Exact registration was not found in the 23 course categories linked on the checked issuer index; no issuer exam date could be verified."),
    "P:2017-001044": ("individual_online_exam", "The current course page names the exact registration and issuer, and says assessment is online. Its current source note understates this identity match."),
    "P:2017-000681": ("issuer_course_not_found", "Exact registration was not found in the 23 course categories linked on the checked issuer index; no issuer exam date could be verified."),
}


def download(name: str, url: str) -> dict:
    response = requests.get(url, timeout=30)
    response.raise_for_status()
    data = response.content
    path = RAW / name
    path.parent.mkdir(parents=True, exist_ok=True)
    if name.endswith(".gz"):
        with gzip.open(path, "wb", compresslevel=9) as stream:
            stream.write(data)
    else:
        path.write_bytes(data)
    return {
        "url": url,
        "status": response.status_code,
        "raw_path": str(path.relative_to(ROOT)).replace("\\", "/"),
        "raw_sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
        "text": BeautifulSoup(data, "html.parser").get_text(" ", strip=True),
    }


def main() -> None:
    db = sqlite3.connect(f"file:{(ROOT / 'catalog.sqlite3').as_posix()}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    rows = [dict(row) for row in db.execute("""
        SELECT q.id, q.name, q.managing_body, q.grade,
               a.highest_grade_reported_count
        FROM qualification q
        JOIN private_acquisition_evidence a ON a.qualification_id = q.id
        WHERE q.family = 'private' AND q.status = '등록완료'
          AND a.period_year = 2025 AND a.highest_grade_reported_count > 1000
          AND NOT EXISTS (
            SELECT 1 FROM exam_event e WHERE e.qualification_id = q.id
              AND COALESCE(e.exam_end, e.exam_start) >= ?
          )
        ORDER BY a.highest_grade_reported_count DESC, q.name LIMIT 15
    """, (CUTOFF,))]
    assert len(rows) == 15
    assert set(row["id"] for row in rows) == set(FINDINGS)

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        direct_results = dict(zip(DIRECT, pool.map(lambda kv: download(*kv[1]), DIRECT.items())))

    # The issuer's popular-course page is incomplete. Check every current
    # category before saying an exact registration is absent from its listing.
    index = download("nile_course_index.html.gz", "https://nile-edu.net/home/order/enroll.php?clc=00000")
    index_data = gzip.open(ROOT / index["raw_path"], "rb").read()
    soup = BeautifulSoup(index_data, "html.parser")
    categories = {}
    for anchor in soup.select('a[href*="enroll.php?clc="]'):
        match = re.search(r"clc=(\d+)", anchor.get("href", ""))
        if match and match.group(1) != "00000":
            categories[match.group(1)] = anchor.get_text(" ", strip=True)

    def get_category(code: str) -> tuple[str, dict]:
        return code, download(
            f"nile_category_{code}.html.gz",
            f"https://nile-edu.net/home/order/enroll.php?clc={code}",
        )

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        category_results = dict(pool.map(get_category, categories))
    assert len(categories) == 23
    normalized_category_text = " ".join(
        re.sub(r"\s*[-–]\s*", "-", source["text"])
        for source in category_results.values()
    )

    # Official KPGA search is scoped to announcement titles, so a zero result
    # is evidence for this search only, not proof of universal nonpublication.
    kpga = download(
        "kpga_2027_notice_titles.json",
        "https://www.kpga7330.com/api/notifications?page=1&limit=100&keyword=2027&type=title",
    )
    kpga_body = json.loads((ROOT / kpga["raw_path"]).read_text(encoding="utf-8"))
    assert kpga_body["pagination"]["total"] == 0

    qualifications = []
    for rank, row in enumerate(rows, 1):
        qid = row["id"]
        code = qid.removeprefix("P:")
        status, explanation = FINDINGS[qid]
        source = direct_results.get(qid)
        if source and qid not in ("P:2008-0118",):
            normalized = re.sub(r"\s*[-–]\s*", "-", source["text"])
            assert code in normalized, f"issuer source lacks registration number: {qid}"
        if status == "issuer_course_not_found":
            assert code not in normalized_category_text, f"found in issuer categories: {qid}"
        if qid == "P:2019-002047":
            assert code in normalized_category_text
        if qid == "P:2020-005716":
            assert "필기" in source["text"] and "실기" in source["text"]
        if qid in ("P:2022-005386", "P:2024-005509"):
            assert "상시운영" in source["text"] and "온라인 시험" in source["text"]
        if status == "individual_online_exam":
            assert "온라인 시험" in source["text"]
        qualification = {
            "rank": rank,
            "qualification_id": qid,
            "name": row["name"],
            "issuer": row["managing_body"],
            "registered_grades": row["grade"],
            "pqi_2025_highest_single_grade_acquirers": row["highest_grade_reported_count"],
            "result": status,
            "finding": explanation,
            "new_future_exam_event": False,
        }
        if source:
            qualification["issuer_source"] = {k: v for k, v in source.items() if k != "text"}
        elif qid == "P:2018-004718":
            qualification["issuer_source"] = {k: v for k, v in kpga.items() if k != "text"}
        else:
            qualification["issuer_source"] = {
                "url": "https://nile-edu.net/home/order/enroll.php?clc=00000",
                "finding_basis": "23_categories_linked_on_checked_index",
            }
        qualifications.append(qualification)

    output = {
        "checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "cutoff": CUTOFF,
        "scope": "Top 15 no-future registered private qualifications with PQI 2025 highest individual-grade acquirers >1000, read-only catalog query",
        "pqi_prior_detail_audit": "audit_pqi_73_no_future_schedule_fields_20261206_private_high_agent.json",
        "new_future_exam_events": 0,
        "category_count_checked_for_nile_issuer": len(categories),
        "nile_course_index": {k: v for k, v in index.items() if k != "text"},
        "nile_category_sources": [
            {"category": categories[code], **{k: v for k, v in result.items() if k != "text"}}
            for code, result in category_results.items()
        ],
        "caveat": "The 23 Nile categories are those linked on the checked issuer index; other direct category URLs may exist. An absent course or notice in the checked public pages is not proof that no exam exists. Course durations, sample certificate dates, and post-pass training were not imported as exam dates.",
        "qualifications": qualifications,
    }
    AUDIT.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"audited={len(qualifications)} new_future_exam_events=0 category_pages={len(categories)}")
    print(AUDIT)


if __name__ == "__main__":
    main()
