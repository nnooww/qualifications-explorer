"""Audit/import AFPK 95th exam with its pending December 2026 result."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "catalog.sqlite3"
AUDIT = ROOT / "audit_ifpk_afpk_round95_result_2026.json"
SOURCE_ID = "ifpk-afpk-round95-2026"
QUALIFICATION_ID = "P:2008-0646"
ISSUER = "사단법인한국재무설계협회"
NOTICE_URL = "https://www.ifpk.org/?data_usn=192449&mnu_usn=67&mode=view&page_no=1"
NOTICE_RAW = "raw/ifpk_afpk_round95_20261206.html"
NOTICE_SHA256 = "e2efbee9538f1dc6d9448c0fda231784bcae3bd47b59b5d823d952da288f953a"
PQI_URL = "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=801"
PQI_RAW = "raw/ifpk_afpk_pqi_20261206.html"
PQI_SHA256 = "45a7d55437ea0b6bb6f3c9953e644002e475ac24b715cba63598cd38861f2b4e"
KST = timezone(timedelta(hours=9))


def checked_text(path: str, expected_sha256: str) -> str:
    raw = (ROOT / path).read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise ValueError(f"Official source SHA-256 changed: {path}")
    text = BeautifulSoup(raw.decode("utf-8"), "html.parser").get_text(" ", strip=True)
    return re.sub(r"\s+", " ", text)


def source_evidence() -> dict:
    notice = checked_text(NOTICE_RAW, NOTICE_SHA256)
    pqi = checked_text(PQI_RAW, PQI_SHA256)
    required_notice = (
        "2026년 제3차(95회) AFPK자격시험 실시 안내",
        "2026-10-08", "2026년 11월 21일", "오후 2시~5시 20분",
        "원서접수 2026년 10월 26일", "11월 9일", "결과 발표 2026년 12월 11일",
    )
    if not all(term in notice for term in required_notice):
        raise ValueError("AFPK 95th issuer notice identity/dates changed")
    if not re.search(r"원서접수 2026년 10월 26일 \(월\) 오전 9:00 ~ 11월 9일 \(월\) 오후 8:00", notice):
        raise ValueError("AFPK 95th registration range changed")
    if not re.search(r"결과 발표 2026년 12월 11일\(금\) 오전 9:00", notice):
        raise ValueError("AFPK 95th result time changed")
    if not all(term in pqi for term in (
        "AFPK(재무설계사)", ISSUER, "2008-0646",
        "2025 단일등급 3 7,785 6,246 2,059",
    )):
        raise ValueError("AFPK PQI registration, issuer or acquisition changed")
    return {
        "qualification_id": QUALIFICATION_ID,
        "issuer": ISSUER,
        "2025_single_grade_acquired": 2059,
        "2025_single_grade_exceeds_1000": True,
        "registration_start": "2026-10-26",
        "registration_end": "2026-11-09",
        "exam_start": "2026-11-21",
        "result_date": "2026-12-11",
        "result_time": "09:00",
    }


def build_event() -> dict:
    dates = source_evidence()
    event = empty_event(f"{SOURCE_ID}:95", SOURCE_ID, 1,
                        "AFPK(재무설계사)", {"round": 95, **dates})
    event.update(
        source_record_id="AFPK:2026:95",
        source_record_url=NOTICE_URL,
        qualification_id=QUALIFICATION_ID,
        qualification_type="등록민간자격",
        exam_title="2026년 제95회 AFPK 자격시험",
        exam_kind="정기시험",
        round_label="제95회",
        phase="unspecified",
        phase_raw="시험",
        schedule_year="2026",
        schedule_year_basis="official_issuer_notice",
        registration_start=dates["registration_start"],
        registration_end=dates["registration_end"],
        exam_date_raw="2026년 11월 21일(토) 오후 2시~5시 20분",
        exam_start=dates["exam_start"],
        exam_end=dates["exam_start"],
        exam_start_time="14:00",
        admission_ticket_available_on="2026-11-16",
        result_date=dates["result_date"],
    )
    return event


def verify_catalog(connection: sqlite3.Connection, event: dict) -> None:
    identity = connection.execute(
        "SELECT name,family,managing_body,status,registration_number,accredited "
        "FROM qualification WHERE id=?", (QUALIFICATION_ID,)).fetchone()
    if identity != ("AFPK(재무설계사)", "private", ISSUER, "등록완료", "2008-0646", "등록"):
        raise ValueError("AFPK existing catalog identity changed")
    duplicate = connection.execute(
        "SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=? "
        "AND source_id<>? LIMIT 1",
        (QUALIFICATION_ID, event["exam_start"], SOURCE_ID),
    ).fetchone()
    if duplicate:
        raise ValueError(f"AFPK 95th exam already saved elsewhere: {duplicate[0]}")


def import_event(connection: sqlite3.Connection, event: dict) -> None:
    verify_catalog(connection, event)
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID, "title": "2026년 제3차(95회) AFPK자격시험 실시 안내",
            "provider": ISSUER, "source_url": NOTICE_URL,
            "raw_path": NOTICE_RAW,
            "retrieved_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
            "source_modified_at": "2026-10-08", "sha256": NOTICE_SHA256,
            "rows": 1,
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.execute(INSERT_EVENT, event)
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("AFPK 95th import violates catalog foreign keys")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DATABASE)
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    event = build_event()
    with sqlite3.connect(args.database, timeout=60) as connection:
        verify_catalog(connection, event)
        if args.do_import:
            import_event(connection, event)
    audit = {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "official_issuer_notice": {"url": NOTICE_URL, "raw": NOTICE_RAW,
                                   "sha256": NOTICE_SHA256, "published_on": "2026-10-08"},
        "pqi_registration_and_acquisition": {"url": PQI_URL, "raw": PQI_RAW,
                                             "sha256": PQI_SHA256},
        "evidence": source_evidence(),
        "event": {key: event[key] for key in (
            "id", "qualification_id", "round_label", "phase",
            "registration_start", "registration_end", "exam_start", "exam_start_time",
            "result_date", "source_record_url")},
        "import_applied": args.do_import,
    }
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n",
                                 encoding="utf-8")
    print(json.dumps({"event_count": 1, "import_applied": args.do_import}))


if __name__ == "__main__":
    main()
