"""Read-only issuer check for the next 15 high-acquirer private qualifications."""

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
RAW = ROOT / "raw" / "private_next15_20261206_private_high_agent"
AUDIT = ROOT / "audit_private_next15_no_future_20261206_private_high_agent.json"
PRIOR_AUDIT = ROOT / "audit_private_top15_no_future_20261206_private_high_agent.json"
CUTOFF = "2026-12-06"
SKIP_OTHER_AGENT = "P:2012-1381"  # 정리수납전문가 is being checked separately.

DIRECT = {
    "P:2017-001040": ("korea_edu_hospital_service_manager.html", "https://www.korea-edu.net/home/curriculum/info.php?item=471"),
    "P:2019-002049": ("nile_cognitive_behavior_counselor.html", "https://nile-edu.net/home/curriculum/info.php?item=612"),
    "P:2017-003360": ("korea_edu_hospital_reception_manager.html", "https://www.korea-edu.net/home/curriculum/info.php?item=448"),
    "P:2016-003204": ("nile_child_teen_counselor.html", "https://nile-edu.net/home/curriculum/info.php?item=670"),
}

NILE_MISSING = {
    "P:2016-003203", "P:2016-002983", "P:2016-002984",
    "P:2016-002636", "P:2017-001915", "P:2016-003209",
    "P:2016-003206", "P:2016-003234",
}
KOREA_EDU_MISSING = {"P:2018-001749", "P:2017-001038", "P:2017-004205"}


def download(filename: str, url: str) -> dict:
    response = requests.get(url, timeout=30)
    response.raise_for_status()
    data = response.content
    path = RAW / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    if filename.endswith(".gz"):
        with gzip.open(path, "wb", compresslevel=9) as stream:
            stream.write(data)
    else:
        path.write_bytes(data)
    return {
        "url": url,
        "http_status": response.status_code,
        "raw_path": str(path.relative_to(ROOT)).replace("\\", "/"),
        "raw_sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
        "text": BeautifulSoup(data, "html.parser").get_text(" ", strip=True),
    }


def normalize(text: str) -> str:
    return re.sub(r"\s*[-–]\s*", "-", text)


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
          AND q.id <> ?
          AND NOT EXISTS (
            SELECT 1 FROM exam_event e WHERE e.qualification_id = q.id
              AND COALESCE(e.exam_end, e.exam_start) >= ?
          )
        ORDER BY a.highest_grade_reported_count DESC, q.name LIMIT 15 OFFSET 15
    """, (SKIP_OTHER_AGENT, CUTOFF))]
    assert len(rows) == 15
    assert {r["id"] for r in rows} == set(DIRECT) | NILE_MISSING | KOREA_EDU_MISSING

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        direct = dict(zip(DIRECT, pool.map(lambda kv: download(*kv[1]), DIRECT.items())))

    prior_data = PRIOR_AUDIT.read_bytes()
    prior = json.loads(prior_data)
    nile_sources = prior["nile_category_sources"]
    nile_texts = []
    for source in nile_sources:
        path = ROOT / source["raw_path"]
        raw = gzip.open(path, "rb").read()
        assert hashlib.sha256(raw).hexdigest() == source["raw_sha256"]
        nile_texts.append(normalize(BeautifulSoup(raw, "html.parser").get_text(" ", strip=True)))
    nile_all = " ".join(nile_texts)
    assert len(nile_sources) == 23

    korea_index = download(
        "korea_edu_course_index.html.gz",
        "https://www.korea-edu.net/home/order/enroll.php?clc=00000",
    )
    index_raw = gzip.open(ROOT / korea_index["raw_path"], "rb").read()
    index_soup = BeautifulSoup(index_raw, "html.parser")
    categories = {}
    for anchor in index_soup.select('a[href*="enroll.php?clc="]'):
        match = re.search(r"clc=(\d+)", anchor.get("href", ""))
        if match and match.group(1) != "00000":
            categories[match.group(1)] = anchor.get_text(" ", strip=True)

    def category(code: str) -> tuple[str, dict]:
        return code, download(
            f"korea_edu_category_{code}.html.gz",
            f"https://www.korea-edu.net/home/order/enroll.php?clc={code}",
        )

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        korea_categories = dict(pool.map(category, categories))
    assert len(korea_categories) == 6
    korea_all = " ".join(normalize(s["text"]) for s in korea_categories.values())

    findings = []
    for rank, row in enumerate(rows, 16):
        qid = row["id"]
        reg = qid.removeprefix("P:")
        if qid in DIRECT:
            source = direct[qid]
            text = normalize(source["text"])
            assert reg in text and row["managing_body"] in text
            assert "온라인 시험" in text
            status = "individual_online_exam"
            reason = "Exact registration and issuer on the current course page; personal online exam, no common future exam date."
            evidence = {k: v for k, v in source.items() if k != "text"}
        elif qid in NILE_MISSING:
            assert reg not in nile_all
            status = "issuer_course_not_found"
            reason = "Exact registration absent from the 23 course categories linked on the checked issuer index; other direct categories may exist, so no future exam date was verified."
            evidence = {"archive": str(PRIOR_AUDIT.relative_to(ROOT)), "category_count": 23}
        else:
            assert qid in KOREA_EDU_MISSING and reg not in korea_all
            status = "operator_linked_categories_not_found"
            reason = "Exact registration absent from the six course categories linked on the public index; additional direct category URLs can exist, so exam status remains unverified."
            evidence = {"linked_category_count": len(korea_categories)}
        findings.append({
            "rank_in_no_future_cohort": rank,
            "qualification_id": qid,
            "name": row["name"],
            "issuer": row["managing_body"],
            "registered_grades": row["grade"],
            "pqi_2025_highest_single_grade_acquirers": row["highest_grade_reported_count"],
            "result": status,
            "reason": reason,
            "source": evidence,
            "new_future_exam_event": False,
        })

    output = {
        "checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "cutoff": CUTOFF,
        "scope": "Next 15 high-acquirer registered private qualifications without future DB exam; P:2012-1381 handled by another agent",
        "pqi_2025_threshold": "highest individual grade reported acquirers >1000",
        "new_future_exam_events": 0,
        "nile_prior_category_archive": {
            "path": str(PRIOR_AUDIT.relative_to(ROOT)),
            "sha256": hashlib.sha256(prior_data).hexdigest(),
            "checked_at_kst": prior["checked_at_kst"],
        },
        "korea_edu_course_index": {k: v for k, v in korea_index.items() if k != "text"},
        "korea_edu_category_sources": [
            {"category": categories[code], **{k: v for k, v in source.items() if k != "text"}}
            for code, source in korea_categories.items()
        ],
        "caveat": "The six Korea Edu categories are only those linked on the checked index; other direct category URLs exist. Absence there does not prove that an exam does not exist. Course windows and sample certificate issue dates were not treated as fixed exams.",
        "qualifications": findings,
    }
    AUDIT.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"audited={len(findings)} new_future_exam_events=0 korea_edu_categories={len(korea_categories)}")
    print(AUDIT)


if __name__ == "__main__":
    main()
