"""Verify and optionally import the issuer's 제122회 창업지도사 2급 exam.

The issuer reports about 9,000 second-grade holders. The 2027 course notice
contains a separate exam notice on PDF page 2; the course dates and course
registration deadline are not used as examination dates.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import fitz
from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw/jidosa_round122_2027_private_high_agent"
PQI = RAW / "pqi.html"
PRESS = RAW / "association_cumulative_press.html"
NOTICE = RAW / "seoul_notice.html"
PDF = RAW / "seoul_round122.pdf"
AUDIT = ROOT / "audit_jidosa_round122_2027_private_high_agent.json"
PQI_URL = "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=1574"
PRESS_URL = "https://jidosa.kr/board/press/1212"
NOTICE_URL = "https://jidosa.kr/board/notice/1310"
PDF_URL = "https://jidosa.kr/api/files/131001/download"
QID = "P:2010-0057"
ISSUER = "(사)한국창업지도사협회"
SOURCE_ID = "jidosa-round122-grade2-2027-private-high-agent"
ACQUISITION_SOURCE_ID = "jidosa-cumulative-grade2-2025-private-high-agent"
EVENT_ID = SOURCE_ID + ":1"
HASHES = {
    PQI: "664785971e24dc2f0a21e136cda7703bba0acb0dab27de2164ce1e9f966e7359",
    PRESS: "8059a5440de62dc9044d5716479f12a980baaf2c7ea359ecda05bd1b12b0905d",
    NOTICE: "ac5d4486478d7d67e270bb0683bc6552ecbf771006371728d5da9e68df0f0f9c",
    PDF: "1f1b1b090f869aa03fe53b16ff961e120cdc42f8951e4ce7c0bfc713df23bb4e",
}


def _soup(path: Path) -> BeautifulSoup:
    return BeautifulSoup(path.read_text(encoding="utf-8"), "html.parser")


def verify_official_sources() -> dict:
    for path, expected in HASHES.items():
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != expected:
            raise ValueError(f"Reviewed source changed: {path.name}: {actual}")

    pqi = _soup(PQI)
    pqi_basics = " ".join(tr.get_text(" ", strip=True)
                          for tr in pqi.select("table.gov_qul_info tr"))
    if ("자격명 창업지도사" not in pqi_basics
            or f"자격발급기관 {ISSUER}" not in pqi_basics
            or "등록번호 2010-0057" not in pqi_basics):
        raise ValueError("PQI qualification name, issuer, or registration number changed")
    annual_rows = [tr.get_text(" ", strip=True) for tr in pqi.select("#grdStatTb tr")
                   if tr.get_text(" ", strip=True).startswith("2025 ")]
    if annual_rows != ["2025 1급 3 131 129 126 97.67",
                       "2025 2급 6 519 490 463 94.49"]:
        raise ValueError("PQI 2025 annual acquisition rows changed")

    press = _soup(PRESS)
    article = press.select_one("article#dic_area")
    if article is None:
        raise ValueError("Issuer-hosted cumulative-acquisition article missing")
    press_text = article.get_text(" ", strip=True)
    if "최근까지 2급 자격 창업지도사 9000여 명, 1급 자격1400여 명 등을 배출했다." not in press_text:
        raise ValueError("Issuer-hosted 2급 9,000-person acquisition statement changed")
    if "2010-0057" not in press.get_text(" ", strip=True):
        raise ValueError("Issuer site registration number changed")

    notice = _soup(NOTICE)
    if notice.title is None or notice.title.get_text(" ", strip=True) != (
            "제122회 창업지도사 2급 서울(1차)교육 개설공고 | 한국창업지도사협회"):
        raise ValueError("Issuer round-122 notice title changed")
    if len([a for a in notice.find_all("a", href=True)
            if a["href"] == "/api/files/131001/download"]) != 1:
        raise ValueError("Issuer notice no longer links reviewed exam PDF")

    with fitz.open(PDF) as document:
        if len(document) != 3:
            raise ValueError("Issuer PDF page count changed")
        course_page = document[0].get_text()
        exam_page = document[1].get_text()
    for phrase in (
        "제122회 창업지도사 2급 교육 자격시험 안내",
        "(1)자격증 수여: 사단법인 한국창업지도사협회장",
        "응시원서접수",
        "~27. 2. 15. (월)",
        "2027. 2. 27. (토)",
        "10:00~12:40",
        "시험일 기준 3주 전후",
        "개별 안내(이메일)",
    ):
        if phrase not in exam_page:
            raise ValueError(f"Issuer's separate exam notice does not confirm {phrase}")
    if ("접수 마감: 2026년 12월 28일(월)" not in course_page
            or "교육 기간: 2027년 1월 6일(수)~1월 8일(금)" not in course_page):
        raise ValueError("Course/exam deadline distinction changed")
    if date(2027, 2, 27).weekday() != 5 or date(2027, 2, 15).weekday() != 0:
        raise ValueError("Issuer PDF weekday conflicts with dates")

    return {
        "qualification_id": QID,
        "qualification_name": "창업지도사",
        "registration_number": "2010-0057",
        "issuer": ISSUER,
        "grade": "2급",
        "round": 122,
        "issuer_reported_approximate_cumulative_grade2_holders": 9000,
        "issuer_reported_approximate_cumulative_grade1_holders": 1400,
        "acquisition_as_of": "2025-06-04",
        "pqi_2025_annual_grade2_acquirers_separate": 463,
        "application_end": "2027-02-15",
        "exam_date": "2027-02-27",
        "exam_time": "10:00~12:40",
        "exact_result_date_published": False,
        "exam_location_published": False,
        "course_registration_end_not_exam_registration_end": "2026-12-28",
    }


def build_event(evidence: dict) -> dict:
    event = empty_event(EVENT_ID, SOURCE_ID, 1, "창업지도사", evidence)
    event.update(
        source_record_id="2010-0057:122:2급",
        source_record_url=PDF_URL,
        qualification_id=QID,
        qualification_type="등록 민간자격",
        exam_title="제122회 창업지도사 2급 자격시험",
        exam_kind="등록 민간자격시험",
        round_label="제122회 2급",
        phase="written",
        phase_raw="객관식 및 주관식 필기",
        schedule_year="2027",
        schedule_year_basis="official_issuer_exam_notice",
        registration_end=evidence["application_end"],
        online_registration_raw="응시원서접수 ~27. 2. 15. (월)",
        online_registration_end=evidence["application_end"],
        exam_date_raw="2027. 2. 27. (토) 10:00~12:40",
        exam_start=evidence["exam_date"],
        exam_end=evidence["exam_date"],
        exam_start_time="10:00",
    )
    return event


def import_event(connection: sqlite3.Connection, event: dict) -> dict:
    evidence = verify_official_sources()
    if event != build_event(evidence):
        raise ValueError("Event differs from verified issuer exam notice")
    identity = connection.execute(
        "SELECT name,family,managing_body,status,grade,registration_number "
        "FROM qualification WHERE id=?", (QID,),
    ).fetchone()
    expected = ("창업지도사", "private", ISSUER, "등록완료", "1급,2급", "2010-0057")
    if identity != expected:
        raise ValueError(f"PQI catalog identity changed: {identity}")
    duplicate = connection.execute(
        "SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=? "
        "AND source_id<>? LIMIT 1", (QID, event["exam_start"], SOURCE_ID),
    ).fetchone()
    if duplicate:
        raise ValueError(f"Another source already records the same sitting: {duplicate[0]}")
    existing = connection.execute(
        "SELECT lower_bound_count,period_end_year,source_id,verdict "
        "FROM qualification_acquisition_evidence WHERE qualification_id=?", (QID,),
    ).fetchone()
    if (existing and existing[2] != ACQUISITION_SOURCE_ID
            and existing[3] == "over_1000_verified"
            and (existing[0] > 9000 or existing[1] > 2025)):
        raise ValueError("Newer or stronger cumulative acquisition evidence already exists")
    before = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
    replaced = connection.execute(
        "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,),
    ).fetchone()[0]
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        for identifier, title, provider, url, path, rows in (
            (ACQUISITION_SOURCE_ID, "한국창업지도사협회 보도자료, 급수별 누적 배출 인원",
             ISSUER, PRESS_URL, PRESS, 1),
            (SOURCE_ID, "제122회 창업지도사 2급 교육 자격시험 안내",
             ISSUER, PDF_URL, PDF, 1),
        ):
            upsert_source(connection, {
                "id": identifier, "title": title, "provider": provider,
                "source_url": url, "raw_path": path.relative_to(ROOT).as_posix(),
                "retrieved_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
                "source_modified_at": None, "sha256": HASHES[path], "rows": rows,
            })
        connection.execute(
            """INSERT INTO qualification_acquisition_evidence
            (qualification_id,lower_bound_count,period_end_year,source_id,
             source_url,source_sha256,verdict,breakdown_json)
            VALUES (?,?,?,?,?,?,?,?)
            ON CONFLICT(qualification_id) DO UPDATE SET
                lower_bound_count=excluded.lower_bound_count,
                period_end_year=excluded.period_end_year,
                source_id=excluded.source_id,
                source_url=excluded.source_url,
                source_sha256=excluded.source_sha256,
                verdict=excluded.verdict,
                breakdown_json=excluded.breakdown_json""",
            (QID, 9000, 2025, ACQUISITION_SOURCE_ID, PRESS_URL, HASHES[PRESS],
             "over_1000_verified", json.dumps({
                 "metric": "approximate_cumulative_issued_grade2_people",
                 "official_wording": "최근까지 2급 자격 창업지도사 9000여 명, 1급 자격1400여 명 등을 배출했다.",
                 "as_of": "2025-06-04", "registration_number": "2010-0057",
                 "grade2_approximate": 9000, "grade1_approximate_separate": 1400,
                 "grades_not_summed_due_to_possible_overlap": True,
                 "annual_2025_PQI_grade2_acquirers_separate": 463,
             }, ensure_ascii=False)),
        )
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.execute(INSERT_EVENT, event)
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("Entrepreneurship-consultant import violates foreign keys")
        after = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
        if after != before - replaced + 1:
            raise ValueError("Entrepreneurship-consultant event count changed unexpectedly")
    return {"before": before, "after": after, "replaced": replaced}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--import", dest="do_import", action="store_true")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    args = parser.parse_args()
    evidence = verify_official_sources()
    event = build_event(evidence)
    outcome = None
    if args.do_import:
        with sqlite3.connect(args.database, timeout=60) as connection:
            outcome = import_event(connection, event)
    audit = {
        "checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "official_sources": [
            {"url": url, "path": path.relative_to(ROOT).as_posix(), "sha256": HASHES[path]}
            for path, url in ((PQI, PQI_URL), (PRESS, PRESS_URL),
                              (NOTICE, NOTICE_URL), (PDF, PDF_URL))
        ],
        "evidence": evidence,
        "event_dates": {
            "registration_start": event["registration_start"],
            "registration_end": event["registration_end"],
            "exam_start": event["exam_start"],
            "result_date": event["result_date"],
            "exam_location": event["exam_location"],
        },
        "scope_note": "The attached PDF page 2 is a separate examination notice. Page 1's 2026-12-28 deadline is for the course. Page 2's 2027-02-15 deadline is for the exam application. The result is only described as about three weeks later, so no result date is inferred.",
        "cumulative_count_note": "The issuer says approximately 9,000 second-grade holders. This grade alone exceeds 1,000; first-grade holders are not added because people may hold both grades.",
        "imported": args.do_import,
        "outcome": outcome,
    }
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"verified": True, "qualification_id": QID,
                      "round": 122, "grade": "2급", "exam_date": event["exam_start"],
                      "imported": args.do_import}, ensure_ascii=False))


if __name__ == "__main__":
    main()
