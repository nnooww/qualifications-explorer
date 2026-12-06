"""Audit 15 distinct popular private credentials with no saved future exam.

One PQI grade-year above 1,000 proves a conservative lifetime lower bound;
counts are not summed across grades or years. No shared database writes.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw" / "private_diverse15_20261206_qnet_next_batch"
OUTPUT = ROOT / "audit_private_diverse15_20261206_qnet_next_batch.json"
KST = timezone(timedelta(hours=9))
IDS = (
    "P:2008-0013",   # 국제무역사
    "P:2008-0218",   # 무역영어
    "P:2008-0280",   # 한자어능력
    "P:2008-0429",   # 신용관리사
    "P:2020-004171", # 은퇴설계전문가
    "P:2021-005427", # 연금상담전문가
    "P:2008-0033",   # 병원행정사
    "P:2018-002754", # 국제선항공예약
    "P:2008-0389",   # 건강보험사
    "P:2025-001566", # 프리다이빙
    "P:2021-005939", # 알파인스키지도자
    "P:2019-003839", # 임산부운동처방사
    "P:2017-001915", # 퍼스널컬러컨설턴트
    "P:2014-2881",   # 병원서비스코디네이터
    "P:2018-001749", # 요양병원코디네이터
)
ISSUER_SOURCES = {
    "kita_trade_exam": "https://newtradecampus.kita.net/page/user_certificate_exam1",
    "korcham_2027_exam_notice": "https://license.korcham.net/customer/popupView.do?num=20543",
    "kaim_hanja_calendar": "http://www.kaim.co.kr/type6/usermagic/user_magic.php?fun=23",
    "fp_qualification_home": "https://cyber.fpkorea.com/main/index.jsp",
    "hanjin_license": "https://www.hanjinsabre.com/Education/License",
    "psa_freediving_courses": "https://www.psaifreediving.com/services-4",
}

# These describe only the pages actually checked. The qualification is retained
# when a future date is unpublished or an issuer's exam area is inaccessible.
ISSUER_REVIEW = {
    "P:2008-0013": {
        "status": "checked_issuer_schedule_no_2027_round",
        "official_url": "https://newtradecampus.kita.net/page/user_certificate_exam1",
        "finding": "The issuer's checked exam page ends with the 2026-11-28 round 67. No 2027 round was verified on this page; an older round is not repeated into 2027.",
        "existing_audit": "audit_private_2027_publication_state_20261206_private_high_agent.json",
    },
    "P:2008-0218": {
        "status": "venue_specific_rolling_exam",
        "official_url": "https://license.korcham.net/customer/popupView.do?num=20543",
        "finding": "The official 2027 notice gives May, August and November Sundays for grade 1, with venue-specific openings. It does not establish a single qualification-wide exam day.",
        "existing_audit": "audit_finance_private_2027_recheck_agent.json",
    },
    "P:2008-0280": {
        "status": "checked_issuer_schedule_no_2027_round",
        "official_url": "http://www.kaim.co.kr/type6/usermagic/user_magic.php?fun=23",
        "finding": "The issuer's checked calendar lists only four 2026 rounds, ending on 2026-11-21. No 2027 exam date was verified there.",
        "existing_audit": "audit_private_2027_publication_state_20261206_private_high_agent.json",
    },
    "P:2008-0429": {
        "status": "issuer_future_notice_unverified",
        "official_url": "https://www.cica.or.kr",
        "finding": "The issuer's current full exam board could not be verified. A third-party 2027 forecast is not an official exam date.",
        "existing_audit": "audit_finance_private_2027_recheck_agent.json",
    },
    "P:2020-004171": {
        "status": "official_exam_application_not_public_calendar",
        "official_url": "https://cyber.fpkorea.com/main/index.jsp",
        "finding": "Issuer home identifies registration 2020-004171 and links a separate ARPS exam application area. No public exact future day was verified. An old course page with another registration number was excluded.",
    },
    "P:2021-005427": {
        "status": "official_exam_application_not_public_calendar",
        "official_url": "https://cyber.fpkorea.com/main/index.jsp",
        "finding": "Issuer home identifies registration 2021-005427 and links a separate CPE exam application area. No public exact future day was verified.",
    },
    "P:2008-0033": {
        "status": "issuer_future_notice_unverified",
        "official_url": "https://www.kcha.or.kr",
        "finding": "The association's 2026 exam notice does not establish a 2027 date; the complete current issuer board was not verified.",
        "existing_audit": "audit_private_2027_publication_state_20261206_private_high_agent.json",
    },
    "P:2018-002754": {
        "status": "course_linked_evaluation_no_common_day_verified",
        "official_url": "https://www.hanjinsabre.com/Education/License",
        "finding": "Issuer identifies the exact qualification, and course pages link assessment to training. Course starts are not a centrally fixed exam day.",
    },
    "P:2008-0389": {
        "status": "issuer_future_notice_unverified",
        "official_url": "https://www.kcha.or.kr",
        "finding": "The 2026-11-08 sitting is past. No 2027 issuer exam day was verified; previous-year dates were not repeated.",
        "existing_audit": "audit_finance_private_2027_recheck_agent.json",
    },
    "P:2025-001566": {
        "status": "training_and_skill_assessment_no_common_day_verified",
        "official_url": "https://www.psaifreediving.com/services-4",
        "finding": "Issuer course and assessment materials did not publish a centrally fixed exam day for the registered grades.",
    },
    "P:2021-005939": {
        "status": "qualification_specific_future_round_unverified",
        "official_url": "https://ski.sports.or.kr/",
        "finding": "The association site was checked for a 2027 Alpine ski instructor certification round. General ski event dates were not treated as a qualification exam.",
    },
    "P:2019-003839": {
        "status": "training_dates_excluded",
        "official_url": "https://momsbodycare.com",
        "finding": "2027 PEC training course dates found via issuer-related publicity are not a separately verified qualification exam day. No examination date was imported.",
    },
    "P:2017-001915": {
        "status": "registered_course_not_matched",
        "official_url": "https://nile-edu.net/home/order/enroll.php?clc=00000",
        "finding": "The checked public course list did not identify this exact registration. Dates for other training courses were excluded.",
    },
    "P:2014-2881": {
        "status": "issuer_future_notice_unverified",
        "official_url": "https://www.kservicecs.com",
        "finding": "The issuer's current public exam area could not be fully verified; no 2027 exam date was imported.",
    },
    "P:2018-001749": {
        "status": "registered_course_not_matched",
        "official_url": "https://www.korea-edu.net/home/order/enroll.php?clc=00000",
        "finding": "The checked education-provider list did not identify this exact registration, so other course dates were excluded.",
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
    for tr in soup.select("#grdStatTb tbody tr"):
        cells = [td.get_text(" ", strip=True) for td in tr.find_all("td", recursive=False)]
        if len(cells) == 7:
            rows.append({"year": int(cells[0]), "grade": cells[1],
                         "acquirers": int(cells[5].replace(",", ""))})
    if not rows:
        raise ValueError(f"Missing PQI acquisition rows: {registration}")
    named = [(r["year"], r["grade"]) for r in rows if r["grade"]]
    if len(set(named)) != len(named):
        raise ValueError(f"Duplicate named PQI grade-year rows: {registration}")
    return rows


def check_one(meta: dict, detail_id: str) -> dict:
    url = f"https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId={detail_id}"
    response = requests.get(url, timeout=40, headers={"User-Agent": "Qualifications-audit/1.0"})
    response.raise_for_status()
    data = response.content
    rows = parse_pqi(data, meta["registration_number"])
    path = RAW / f"{meta['registration_number']}.html"
    path.write_bytes(data)
    year_counts = {year: sum(r["year"] == year for r in rows)
                   for year in {r["year"] for r in rows}}
    eligible = [row for row in rows if row["grade"] or year_counts[row["year"]] == 1]
    if not eligible:
        raise ValueError(f"No grade-specific or unique-year PQI count: {meta['id']}")
    best = max(eligible, key=lambda row: row["acquirers"])
    if best["acquirers"] <= 1000:
        raise ValueError(f"Threshold not proven: {meta['id']}")
    return {
        **meta,
        "pqi_url": url,
        "pqi_raw_path": path.relative_to(ROOT).as_posix(),
        "pqi_sha256": hashlib.sha256(data).hexdigest(),
        "max_single_grade_year": best,
        "threshold_over_1000_proven": True,
        "count_policy": "One reported grade in one year; no summation across grades/years",
        "issuer_review": ISSUER_REVIEW[meta["id"]],
    }


def metadata() -> list[dict]:
    with sqlite3.connect(f"file:{(ROOT / 'catalog.sqlite3').as_posix()}?mode=ro", uri=True) as db:
        result = []
        for identifier in IDS:
            row = db.execute("SELECT id,name,grade,managing_body,registration_number,status "
                             "FROM qualification WHERE id=? AND family='private'", (identifier,)).fetchone()
            if row is None or row[-1] != "등록완료" or identifier != "P:" + row[4]:
                raise ValueError(f"Inactive or mismatched registration: {identifier}")
            if db.execute("SELECT 1 FROM exam_event WHERE qualification_id=? AND exam_start>=?",
                          (identifier, datetime.now(KST).date().isoformat())).fetchone():
                raise ValueError(f"Future event already stored: {identifier}")
            result.append(dict(zip(("id", "name", "grades", "issuer", "registration_number"), row[:5])))
    return result


def snapshot_issuer(item: tuple[str, str]) -> tuple[str, dict]:
    name, url = item
    try:
        response = requests.get(url, timeout=25, headers={"User-Agent": "Mozilla/5.0"})
        response.raise_for_status()
        data = response.content
        if len(data) > 10_000_000:
            raise ValueError("Oversized public issuer response")
        path = RAW / f"issuer_{name}.html"
        path.write_bytes(data)
        return name, {"url": url, "response_url": response.url, "status": response.status_code,
                      "raw_path": path.relative_to(ROOT).as_posix(), "bytes": len(data),
                      "sha256": hashlib.sha256(data).hexdigest()}
    except (requests.RequestException, ValueError) as error:
        return name, {"url": url, "status": "unavailable", "error_type": type(error).__name__}


def main() -> None:
    if set(ISSUER_REVIEW) != set(IDS):
        raise ValueError("Issuer review must cover exactly the selected cohort")
    links = json.loads((ROOT / "pqi_detail_links.json").read_text(encoding="utf-8"))["by_qualification"]
    RAW.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=3) as pool:
        checked = list(pool.map(lambda m: check_one(m, links[m["id"]]), metadata()))
    with ThreadPoolExecutor(max_workers=3) as pool:
        issuer_snapshots = dict(pool.map(snapshot_issuer, ISSUER_SOURCES.items()))
    audit = {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "scope": "15 distinct high-acquirer private registrations with no saved future day",
        "shared_database_modified": False,
        "threshold_definition": "At least one official PQI grade-year >1,000 acquirers is a conservative lifetime lower bound, not an exact cumulative distinct-holder total.",
        "qualification_count": len(checked),
        "threshold_proven": len(checked),
        "new_importable_future_events": 0,
        "issuer_snapshots": issuer_snapshots,
        "qualifications": checked,
    }
    OUTPUT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"qualifications": len(checked), "threshold_proven": len(checked),
                      "new_importable_future_events": 0}))


def verify() -> None:
    audit = json.loads(OUTPUT.read_text(encoding="utf-8"))
    checked = audit["qualifications"]
    assert {row["id"] for row in checked} == set(IDS)
    assert audit["qualification_count"] == audit["threshold_proven"] == 15
    for row in checked:
        assert row["registration_number"] == row["id"][2:]
        assert row["max_single_grade_year"]["acquirers"] > 1000
        data = (ROOT / row["pqi_raw_path"]).read_bytes()
        assert hashlib.sha256(data).hexdigest() == row["pqi_sha256"]
        assert parse_pqi(data, row["registration_number"])
    for source in audit["issuer_snapshots"].values():
        if source["status"] != 200:
            continue
        data = (ROOT / source["raw_path"]).read_bytes()
        assert len(data) == source["bytes"]
        assert hashlib.sha256(data).hexdigest() == source["sha256"]
    print("Verified 15 registration numbers, PQI grade-year counts and raw hashes")


if __name__ == "__main__":
    if sys.argv[1:] == ["--verify"]:
        verify()
    elif not sys.argv[1:]:
        main()
    else:
        raise SystemExit("Usage: python audit_private_diverse15_20261206_qnet_next_batch.py [--verify]")
