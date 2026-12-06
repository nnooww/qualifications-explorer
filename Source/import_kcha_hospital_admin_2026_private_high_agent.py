"""Verify and optionally import the issuer's completed 2026 병원행정사 exam.

An original issuer letter explicitly names 병원행정사, but its deadline and
planned result date were superseded by the issuer's later direct PDF and
actual result announcement. The 2026 exam is history, not a 2027 prediction.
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
PDF = ROOT / "raw/kcha_2026_hospital_admin_issuer_direct_20261206_private_high_agent.pdf"
OLD_LETTER = ROOT / "raw/kcha_2026_hospital_admin_original_letter_20261206_private_high_agent.pdf"
RESULT_HTML = ROOT / "raw/kcha_2026_hospital_admin_result_notice_20261206_private_high_agent.html"
PQI = ROOT / "raw/pqi_hospital_admin_2008_0033_20261206_private_high_agent.html"
AUDIT = ROOT / "audit_kcha_hospital_admin_2026_private_high_agent.json"
PDF_URL = "http://www.kcha.or.kr/download/14454"
OLD_LETTER_URL = "https://www.sn.ac.kr/bbs/healthcare/829/154873/download.do"
RESULT_URL = "http://www.kcha.or.kr/center/board/notice/view?idx=44674"
PQI_URL = "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=68"
QID = "P:2008-0033"
SOURCE_ID = "kcha-hospital-admin-2026-history-private-high-agent"
EVENT_ID = SOURCE_ID + ":1"
ISSUER = "(사)대한병원행정관리자협회"
HASHES = {
    PDF: "9ca4594e8fcd713bd327f1703e723659e6b6edfc63430428a3877abea65573c4",
    OLD_LETTER: "19290b2c6b9c41ceb1a7fc6b00cfe52b24cdd1cffc65acfacb6ba78610317727",
    RESULT_HTML: "c42bf9b39a77d68508cb17c7fb02ddbb6e17bceb933c14d6acb799b6dbc351fc",
    PQI: "59da66aaecf5e3e398ec533812d09af46e7507b83fbea279d23802bd7924107f",
}


def compact(value: str) -> str:
    return re.sub(r"\s+", "", value)


def verify_official_sources() -> dict:
    for path, expected in HASHES.items():
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != expected:
            raise ValueError(f"Reviewed source changed: {path.name}: {actual}")

    with fitz.open(PDF) as document:
        if len(document) != 13:
            raise ValueError("Issuer's final 병원행정사 PDF page count changed")
        first, second, third = (compact(document[i].get_text()) for i in range(3))
    for phrase in (
        "“국가공인병원행정사”자격시험안내문",
        "병원행정사(공인증서보건복지부제2021-2호)",
        "시험관리기관:사단법인대한병원행정관리자협회",
        "시험일시:2026년11월8일(일),09:00~11:00",
        "접수기간:2026년9월9일(수)～10월15일(목)18:00중상시",
    ):
        if phrase not in first:
            raise ValueError(f"Issuer PDF does not confirm {phrase}")
    if "합격자발표:2026년11월30일(월)" not in second:
        raise ValueError("Issuer PDF planned result changed")
    if "문제형식:4지선다형객관식" not in third:
        raise ValueError("Issuer PDF exam method changed")

    with fitz.open(OLD_LETTER) as document:
        original = compact(document[0].get_text())
        original_exam = compact(document[1].get_text())
    if ("2026년자격시험(국가공인병원행정사,건강보험사)공고" not in original
            or "병원행정사(09:00～11:00)" not in original
            or "시험관리기관:사단법인대한병원행정관리자협회" not in original_exam):
        raise ValueError("The original issuer letter does not independently name this exam")

    soup = BeautifulSoup(RESULT_HTML.read_bytes(), "html.parser")
    title = soup.select_one(".b-boardview-top__title")
    metadata = soup.select_one(".b-boardview-top-desc")
    if (title is None or title.get_text(" ", strip=True)
            != "2026년 국가공인 병원행정사 및 건강보험사 자격시험 결과발표"
            or metadata is None
            or "등록일 : 2026-11-26 13:58" not in metadata.get_text(" ", strip=True)):
        raise ValueError("Issuer's actual hospital-administrator result announcement changed")

    pqi = BeautifulSoup(PQI.read_bytes(), "html.parser")
    pqi_text = pqi.get_text(" ", strip=True)
    if ("자격명 병원행정사 자격발급기관 (사)대한병원행정관리자협회" not in pqi_text
            or "등록번호 2008-0033" not in pqi_text):
        raise ValueError("PQI registration number or issuer changed")
    rows = [tr.get_text(" ", strip=True) for tr in pqi.find_all("tr")
            if tr.get_text(" ", strip=True).startswith("2025 등급없음(공인) ")]
    if rows != ["2025 등급없음(공인) 1 2,241 2,109 1,689 80.09"]:
        raise ValueError("PQI's 2025 single-grade acquisition lower bound changed")

    return {
        "qualification_id": QID,
        "registration_number": "2008-0033",
        "qualification_name": "병원행정사",
        "issuer": ISSUER,
        "2025_single_grade_acquirers": 1689,
        "registration_start": "2026-09-09",
        "registration_end": "2026-10-15",
        "exam_date": "2026-11-08",
        "exam_time": "09:00~11:00",
        "regions": "서울 및 경기, 부산, 대구, 대전, 광주, 전북, 충북",
        "pdf_planned_result_date": "2026-11-30",
        "actual_result_announcement_date": "2026-11-26",
    }


def build_event(row: dict) -> dict:
    event = empty_event(EVENT_ID, SOURCE_ID, 1, "병원행정사", row)
    event.update(
        source_record_id="2008-0033:2026",
        source_record_url=PDF_URL,
        qualification_id=QID,
        qualification_type="등록 민간자격",
        exam_title="2026년 병원행정사 자격시험",
        exam_kind="국가공인 민간자격시험",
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
        exam_date_raw="2026년 11월 8일 (일) 09:00~11:00",
        exam_start=row["exam_date"],
        exam_end=row["exam_date"],
        exam_start_time="09:00",
        exam_location=row["regions"],
        admission_ticket_available_on="2026-10-30",
        result_date=row["actual_result_announcement_date"],
    )
    return event


def import_event(connection: sqlite3.Connection, event: dict) -> dict:
    identity = connection.execute(
        "SELECT name,family,managing_body,status,grade,registration_number "
        "FROM qualification WHERE id=?", (QID,),
    ).fetchone()
    if identity != ("병원행정사", "private", ISSUER, "등록완료", "등급없음", "2008-0033"):
        raise ValueError(f"PQI catalog identity changed: {identity}")
    duplicate = connection.execute(
        "SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=? "
        "AND source_id<>? LIMIT 1", (QID, event["exam_start"], SOURCE_ID),
    ).fetchone()
    if duplicate:
        raise ValueError(f"Another source already records the same sitting: {duplicate[0]}")
    before = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
    replaced = connection.execute(
        "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,),
    ).fetchone()[0]
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "2026년 국가공인 병원행정사 자격시험 안내문",
            "provider": "사단법인 대한병원행정관리자협회",
            "source_url": PDF_URL,
            "raw_path": PDF.relative_to(ROOT).as_posix(),
            "retrieved_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
            "source_modified_at": None,
            "sha256": HASHES[PDF],
            "rows": 1,
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.execute(INSERT_EVENT, event)
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("Hospital-administrator import violates foreign keys")
        after = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
        if after != before - replaced + 1:
            raise ValueError("Hospital-administrator event count changed unexpectedly")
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
        "qualification_id": QID,
        "registration_number": "2008-0033",
        "official_sources": [
            {"url": PDF_URL, "path": PDF.relative_to(ROOT).as_posix(), "sha256": HASHES[PDF]},
            {"url": RESULT_URL, "path": RESULT_HTML.relative_to(ROOT).as_posix(), "sha256": HASHES[RESULT_HTML]},
            {"url": PQI_URL, "path": PQI.relative_to(ROOT).as_posix(), "sha256": HASHES[PQI]},
            {"url": OLD_LETTER_URL, "path": OLD_LETTER.relative_to(ROOT).as_posix(), "sha256": HASHES[OLD_LETTER]},
        ],
        "evidence": evidence,
        "supersession": "Original 2026 letter gave registration end 10/8 and planned result 12/8. Later direct issuer PDF changed registration end to 10/15 and planned result to 11/30. The issuer posted actual results for 병원행정사 on 11/26.",
        "future_2027_exam_date_inferred": False,
        "imported": args.do_import,
        "outcome": outcome,
    }
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"verified": True, "qualification_id": QID,
                      "exam_date": evidence["exam_date"], "imported": args.do_import}, ensure_ascii=False))


if __name__ == "__main__":
    main()
