"""Check 15 more high-acquirer private registrations for a future exam day.

Official PQI grade-year counts prove a conservative >1,000 lower bound.
Issuer and course-provider pages are kept separate. The database is read-only.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

from audit_private_diverse15_20261206_qnet_next_batch import parse_pqi


ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw" / "private_additional15_20261206_qnet_next_batch"
OUTPUT = ROOT / "audit_private_additional15_20261206_qnet_next_batch.json"
KST = timezone(timedelta(hours=9))
IDS = (
    "P:2008-0221", "P:2018-001151", "P:2017-001391",
    "P:2017-002050", "P:2017-004414", "P:2018-005340",
    "P:2019-000525", "P:2016-002714", "P:2017-001038",
    "P:2017-004205", "P:2018-004718", "P:2017-002251",
    "P:2017-001040", "P:2017-003360", "P:2012-1381",
)
CHECKED_PUBLIC_PAGES = {
    "korcham_2027_notice": "https://license.korcham.net/customer/popupView.do?num=20543",
    "nanoedu_home": "http://www.nanoedu.kr/",
    "bookplays_home": "http://www.bookplays.com/main/?load_popup=1",
    "kpga_2027_title_search": "https://www.kpga7330.com/api/notifications?page=1&limit=10&keyword=2027&type=title",
    "kpga_2027_content_search": "https://www.kpga7330.com/api/notifications?page=1&limit=10&keyword=2027&type=content",
    "kpga_instructor_notices": "https://www.kpga7330.com/api/notifications?page=1&limit=30&keyword=%EC%A7%80%EB%8F%84%EC%9E%90&type=title",
    "kapo_home": "https://www.kapo100.org/",
    "pet_management_provider": "https://www.korea-edu.net/home/curriculum/info.php?item=501",
    "pet_behavior_provider": "https://korea-license.com/home/curriculum/info.php?item=502",
    "pet_funeral_provider": "https://www.v-q.co.kr/home/curriculum/info.php?item=557",
    "silver_hospital_provider": "https://www.korea-edu.net/home/curriculum/info.php?item=498",
    "hospital_service_provider": "https://www.korea-edu.net/home/curriculum/info.php?item=471",
    "hospital_reception_provider": "https://www.korea-edu.net/home/curriculum/info.php?item=448",
}
REVIEW = {
    "P:2008-0221": ("venue_specific_rolling_exam", "The issuer's 2027 notice describes year-round, venue-specific openings; no nationwide fixed day."),
    "P:2018-001151": ("issuer_schedule_unverified", "PQI's schedule field is empty. The issuer home does not establish a 2027 qualification exam day."),
    "P:2017-001391": ("provider_online_exam", "The provider names the exact registration and issuer and describes an online exam; no fixed common day."),
    "P:2017-002050": ("provider_online_exam", "The provider names the exact registration and issuer and describes an online exam; no fixed common day."),
    "P:2017-004414": ("provider_online_exam", "The provider names the exact registration and issuer and describes an online exam; no fixed common day."),
    "P:2018-005340": ("issuer_course_guide", "Issuer page is a qualification course guide, not a dated qualification exam announcement."),
    "P:2019-000525": ("issuer_course_guide", "Issuer page is a qualification course guide, not a dated qualification exam announcement."),
    "P:2016-002714": ("registered_course_not_matched", "Checked course listing did not establish an exam date for this exact registration."),
    "P:2017-001038": ("registered_course_not_matched", "Checked course listing did not establish an exam date for this exact registration."),
    "P:2017-004205": ("registered_course_not_matched", "Checked course listing did not establish an exam date for this exact registration."),
    "P:2018-004718": ("official_2027_notice_not_found", "Issuer's public notice API has no title match for 2027; current instructor notices are for 2026. Other sports qualification dates are excluded."),
    "P:2017-002251": ("provider_online_exam", "The provider's exact course describes an individual online exam; course dates are not a common exam day."),
    "P:2017-001040": ("provider_online_exam", "The provider's exact course describes an individual online exam; course dates are not a common exam day."),
    "P:2017-003360": ("provider_online_exam", "The provider's exact course describes an individual online exam; course dates are not a common exam day."),
    "P:2012-1381": ("individual_or_local_exam", "Issuer home links education by location and a separate exam login; no nationally fixed day was verified."),
}


def read_metadata() -> list[dict]:
    with sqlite3.connect(f"file:{(ROOT / 'catalog.sqlite3').as_posix()}?mode=ro", uri=True) as db:
        rows = []
        for identifier in IDS:
            source = db.execute(
                "SELECT id,name,grade,managing_body,registration_number,status "
                "FROM qualification WHERE id=? AND family='private'", (identifier,),
            ).fetchone()
            if source is None or source[-1] != "등록완료" or source[4] != identifier[2:]:
                raise ValueError(f"Inactive or mismatched PQI registration: {identifier}")
            if db.execute("SELECT 1 FROM exam_event WHERE qualification_id=? AND exam_start>=?",
                          (identifier, datetime.now(KST).date().isoformat())).fetchone():
                raise ValueError(f"Already has a saved future exam: {identifier}")
            rows.append(dict(zip(("id", "name", "grades", "issuer", "registration_number"), source[:5])))
    return rows


def pqi_one(meta: dict, link_id: str) -> dict:
    url = f"https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId={link_id}"
    response = requests.get(url, timeout=35, headers={"User-Agent": "Qualifications-audit/1.0"})
    response.raise_for_status()
    data = response.content
    rows = parse_pqi(data, meta["registration_number"])
    # A blank-grade row counts only when it is the sole row in that year.
    counts = {year: sum(r["year"] == year for r in rows)
              for year in {r["year"] for r in rows}}
    eligible = [r for r in rows if r["grade"] or counts[r["year"]] == 1]
    if not eligible:
        raise ValueError(f"No single-grade acquisition count: {meta['id']}")
    best = max(eligible, key=lambda row: row["acquirers"])
    if best["acquirers"] <= 1000:
        raise ValueError(f"Threshold not established: {meta['id']}")
    file = RAW / f"pqi_{meta['registration_number']}.html"
    file.write_bytes(data)
    status, finding = REVIEW[meta["id"]]
    return {**meta, "pqi_url": url, "pqi_raw_path": file.relative_to(ROOT).as_posix(),
            "pqi_sha256": hashlib.sha256(data).hexdigest(),
            "max_single_grade_year": best, "threshold_over_1000_proven": True,
            "issuer_review": {"status": status, "finding": finding}}


def public_page(item: tuple[str, str]) -> tuple[str, dict]:
    name, url = item
    try:
        response = requests.get(url, timeout=25, headers={"User-Agent": "Mozilla/5.0"})
        response.raise_for_status()
        data = response.content
        if data[:2] == b"\x1f\x8b":
            data = gzip.decompress(data)
        if len(data) > 10_000_000:
            raise ValueError("Public page is too large")
        extension = ".json" if "application/json" in response.headers.get("Content-Type", "") else ".html"
        file = RAW / f"public_{name}{extension}"
        file.write_bytes(data)
        return name, {"url": url, "response_url": response.url, "status": response.status_code,
                      "raw_path": file.relative_to(ROOT).as_posix(), "bytes": len(data),
                      "sha256": hashlib.sha256(data).hexdigest()}
    except (requests.RequestException, ValueError, OSError) as error:
        return name, {"url": url, "status": "unavailable", "error_type": type(error).__name__}


def main() -> None:
    if len(IDS) != 15 or set(IDS) != set(REVIEW):
        raise ValueError("Review scope is incomplete")
    links = json.loads((ROOT / "pqi_detail_links.json").read_text(encoding="utf-8"))["by_qualification"]
    RAW.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=3) as pool:
        qualifications = list(pool.map(lambda m: pqi_one(m, links[m["id"]]), read_metadata()))
    with ThreadPoolExecutor(max_workers=4) as pool:
        checked_pages = dict(pool.map(public_page, CHECKED_PUBLIC_PAGES.items()))
    kpga_title = checked_pages.get("kpga_2027_title_search", {})
    kpga_search = None
    if kpga_title.get("status") == 200:
        result = json.loads((ROOT / kpga_title["raw_path"]).read_text(encoding="utf-8"))
        if result.get("pagination", {}).get("total") != 0:
            raise ValueError("Issuer has a 2027 title; manually inspect before finalizing")
        content_page = checked_pages.get("kpga_2027_content_search", {})
        instructor_page = checked_pages.get("kpga_instructor_notices", {})
        if content_page.get("status") == instructor_page.get("status") == 200:
            content = json.loads((ROOT / content_page["raw_path"]).read_text(encoding="utf-8"))
            instructors = json.loads((ROOT / instructor_page["raw_path"]).read_text(encoding="utf-8"))
            kpga_search = {
                "title_2027_total": result["pagination"]["total"],
                "content_2027_total": content["pagination"]["total"],
                "content_hit_titles": [row["title"] for row in content.get("data", [])],
                "latest_instructor_notice": [
                    {"created_at": row["createdAt"], "title": row["title"]}
                    for row in instructors.get("data", [])[:3]
                ],
            }
    audit = {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "scope": "15 additional distinct active private qualifications with PQI single-grade-year acquirers >1000",
        "qualification_count": len(qualifications),
        "threshold_proven": sum(r["threshold_over_1000_proven"] for r in qualifications),
        "new_importable_future_events": 0,
        "shared_database_modified": False,
        "count_policy": "No grade/year summation; one named grade-year or a sole ungraded annual row.",
        "kpga_public_notice_search": kpga_search,
        "official_and_provider_public_pages": checked_pages,
        "qualifications": qualifications,
    }
    OUTPUT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"checked": len(qualifications), "threshold_proven": audit["threshold_proven"],
                      "public_pages_saved": sum(x.get("status") == 200 for x in checked_pages.values()),
                      "future_exam_events": 0}))


def verify() -> None:
    audit = json.loads(OUTPUT.read_text(encoding="utf-8"))
    assert {q["id"] for q in audit["qualifications"]} == set(IDS)
    assert audit["qualification_count"] == audit["threshold_proven"] == 15
    for row in audit["qualifications"]:
        assert row["registration_number"] == row["id"][2:]
        assert row["max_single_grade_year"]["acquirers"] > 1000
        data = (ROOT / row["pqi_raw_path"]).read_bytes()
        assert hashlib.sha256(data).hexdigest() == row["pqi_sha256"]
        assert parse_pqi(data, row["registration_number"])
    for row in audit["official_and_provider_public_pages"].values():
        if row["status"] != 200:
            continue
        data = (ROOT / row["raw_path"]).read_bytes()
        assert len(data) == row["bytes"]
        assert hashlib.sha256(data).hexdigest() == row["sha256"]
    print("Verified 15 PQI registrations, acquisition counts and public snapshots")


if __name__ == "__main__":
    if sys.argv[1:] == ["--verify"]:
        verify()
    elif not sys.argv[1:]:
        main()
    else:
        raise SystemExit("Usage: python audit_private_additional15_20261206_qnet_next_batch.py [--verify]")
