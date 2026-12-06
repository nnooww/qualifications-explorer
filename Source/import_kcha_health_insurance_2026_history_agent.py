"""Import KCHA's completed 2026 health-insurance qualification exam.

The issuer's current exam PDF supersedes an older university mirror for the
registration deadline. Its later result announcement supersedes the PDF's
planned result date. Default mode only validates evidence and writes an audit;
--import is required to change a database.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import fitz
from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
PDF = ROOT / "raw/kcha_2026_health_insurance_issuer_direct_20261205_agent.pdf"
RESULT_HTML = ROOT / "raw/kcha_2026_results_notice_20261205_agent.html"
RESULT_IMAGE = ROOT / "raw/kcha_2026_results_notice_image_20261204_agent.jpg"
PQI = ROOT / "raw/private_b_pqi_2008-0389_20261125.html"
OLD_NOTICE = ROOT / "raw/kcha_2026_exam_issuer_notice_university_mirror_20261125.pdf"
AUDIT = ROOT / "audit_kcha_health_insurance_2026_history_agent.json"
SOURCE_ID = "kcha-health-insurance-2026-exam-history"
SOURCE_URL = "http://www.kcha.or.kr/download/14455"
RESULT_URL = "http://www.kcha.or.kr/center/board/notice/view?idx=44674"
QUALIFICATION_ID = "P:2008-0389"
ISSUER = "(사)대한병원행정관리자협회"
HASHES = {
    PDF: "1b3451a2d68339c1352e18397356cdeaee2ba797bb21428e6c884509502a3d63",
    RESULT_HTML: "c42bf9b39a77d68508cb17c7fb02ddbb6e17bceb933c14d6acb799b6dbc351fc",
    RESULT_IMAGE: "d4218f472bfff6e297c3f8de6de9e6884cf682ecd186aef23aa7dc9bbefb282a",
    PQI: "e98b0542605ddc1054f6d1f67a37fb7d7f1eeff2087a128f2b008a37cf80ab72",
    OLD_NOTICE: "19290b2c6b9c41ceb1a7fc6b00cfe52b24cdd1cffc65acfacb6ba78610317727",
}


def compact(value: str) -> str:
    return re.sub(r"\s+", "", value)


def official_row() -> dict:
    for path, expected in HASHES.items():
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f"Reviewed source changed: {path.name}")

    with fitz.open(PDF) as document:
        if len(document) != 12:
            raise ValueError("Unexpected KCHA health-insurance notice length")
        first, second, third = (compact(document[i].get_text()) for i in range(3))
    identity = (
        "건강보험사자격시험안내문",
        "건강보험사(민간자격등록제2008-0389호)",
        "자격시험관리기관:사단법인대한병원행정관리자협회",
    )
    if any(value not in first for value in identity):
        raise ValueError("KCHA PDF does not match the exact qualification and issuer")
    if "시험일시:2026년11월8일(일),11:30~13:30" not in first:
        raise ValueError("KCHA health-insurance exam date/time changed")
    if "접수기간:2026년9월9일(수)～10월15일(목)18:00중상시" not in first:
        raise ValueError("KCHA updated registration period changed")
    if "합격자발표:2026년11월30일(월)" not in second:
        raise ValueError("The superseded PDF result plan changed")
    if "문제형식:4지선다형객관식" not in third:
        raise ValueError("KCHA exam method changed")

    soup = BeautifulSoup(RESULT_HTML.read_bytes(), "html.parser")
    title = soup.select_one(".b-boardview-top__title")
    metadata = soup.select_one(".b-boardview-top-desc")
    result_image = soup.select_one('.b-boardview-content img[src="/download/14522"]')
    if (title is None or title.get_text(" ", strip=True)
            != "2026년 국가공인 병원행정사 및 건강보험사 자격시험 결과발표"
            or metadata is None
            or "등록일 : 2026-11-26 13:58" not in metadata.get_text(" ", strip=True)
            or result_image is None):
        raise ValueError("KCHA's actual result announcement no longer matches")

    pqi = BeautifulSoup(PQI.read_bytes(), "html.parser").get_text(" ", strip=True)
    if ("자격명 건강보험사 자격발급기관 (사)대한병원행정관리자협회" not in pqi
            or "등록번호 2008-0389" not in pqi
            or "자격정보 등급없음" not in pqi
            or not re.search(r"2025\s+등급없음\s+1\s+1,330\s+1,286\s+1,040", pqi)):
        raise ValueError("PQI registration, grade or >1000 acquisition evidence changed")

    return {
        "qualification_id": QUALIFICATION_ID,
        "registration_number": "2008-0389",
        "qualification_name": "건강보험사",
        "grade": "등급없음",
        "issuer": ISSUER,
        "acquisitions_2025": 1040,
        "registration_start": "2026-09-09",
        "registration_end": "2026-10-15",
        "registration_close_time": "18:00",
        "exam_date": "2026-11-08",
        "exam_time": "11:30~13:30",
        "exam_region": "서울 및 경기, 부산, 대구, 대전, 광주, 전북, 충북",
        "planned_result_date_in_exam_pdf": "2026-11-30",
        "actual_result_announcement_posted_at": "2026-11-26 13:58",
        "result_date": "2026-11-26",
        "result_evidence_url": RESULT_URL,
    }


def build_event(row: dict) -> dict:
    event = empty_event(
        f"{SOURCE_ID}:1", SOURCE_ID, 1, row["qualification_name"], row,
    )
    event.update(
        source_record_id="2008-0389:2026",
        source_record_url=SOURCE_URL,
        qualification_id=QUALIFICATION_ID,
        qualification_type="등록 민간자격",
        exam_title="2026년 건강보험사 자격시험",
        exam_kind="민간자격시험",
        round_label="2026년",
        phase="written",
        phase_raw="4지선다형 객관식",
        schedule_year="2026",
        schedule_year_basis="official_issuer_notice",
        registration_start=row["registration_start"],
        registration_end=row["registration_end"],
        online_registration_raw="2026년 9월 9일 ~ 10월 15일 18:00",
        online_registration_start=row["registration_start"],
        online_registration_end=row["registration_end"],
        exam_date_raw="2026년 11월 8일 (일) 11:30~13:30",
        exam_start=row["exam_date"],
        exam_end=row["exam_date"],
        exam_start_time="11:30",
        exam_location=row["exam_region"],
        admission_ticket_available_on="2026-10-30",
        result_date=row["result_date"],
    )
    return event


def import_event(connection: sqlite3.Connection, event: dict) -> None:
    identity = connection.execute(
        "SELECT name, family, managing_body, status, registration_number "
        "FROM qualification WHERE id=?", (QUALIFICATION_ID,),
    ).fetchone()
    if identity is None or tuple(identity) != (
            "건강보험사", "private", ISSUER, "등록완료", "2008-0389"):
        raise ValueError(f"Current PQI catalog identity changed: {identity}")
    duplicate = connection.execute(
        "SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=? "
        "AND source_id<>? LIMIT 1",
        (QUALIFICATION_ID, event["exam_start"], SOURCE_ID),
    ).fetchone()
    if duplicate:
        raise ValueError(f"Another source already supplied this sitting: {duplicate}")
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "2026년 건강보험사 자격시험 안내문",
            "provider": ISSUER,
            "source_url": SOURCE_URL,
            "raw_path": str(PDF.relative_to(ROOT)).replace("\\", "/"),
            "retrieved_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
            "source_modified_at": None,
            "sha256": HASHES[PDF],
            "rows": 1,
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.execute(INSERT_EVENT, event)


def audit_row(row: dict, imported: bool) -> dict:
    return {
        "checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "imported": imported,
        "issuer_pdf_url": SOURCE_URL,
        "result_announcement_url": RESULT_URL,
        "source_hashes": {
            str(path.relative_to(ROOT)).replace("\\", "/"): sha
            for path, sha in HASHES.items()
        },
        "qualification": {
            key: row[key] for key in (
                "qualification_id", "registration_number", "qualification_name",
                "grade", "issuer", "acquisitions_2025",
            )
        },
        "historical_exam": {
            key: row[key] for key in (
                "registration_start", "registration_end", "registration_close_time",
                "exam_date", "exam_time", "exam_region", "result_date",
            )
        },
        "supersession": {
            "older_university_mirror": "Original 2026 letter gave registration end 2026-10-08 and planned result 2026-12-08; issuer's later directly hosted PDF changed both.",
            "issuer_pdf_result_plan": "The later PDF planned 2026-11-30; the issuer posted an actual exam-results announcement on 2026-11-26 at 13:58, explicitly naming 건강보험사 and linking result confirmation. Use announcement date as result_date.",
        },
        "future_exam_date": None,
        "future_exam_status": "2027 fixed exam date not verified; do not infer from the 2026 sitting",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    row = official_row()
    event = build_event(row)
    if args.do_import:
        with sqlite3.connect(args.database, timeout=60) as connection:
            import_event(connection, event)
    args.audit_output.write_text(
        json.dumps(audit_row(row, args.do_import), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({"imported": args.do_import, "historical_events": 1,
                      "future_exam_date": None}, ensure_ascii=False))


if __name__ == "__main__":
    main()
