"""Link KMA's published second-day climate-disclosure exam to its PQI record."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw" / "kma_climate_2026_dec_20261125.html"
AUDIT = ROOT / "audit_kma_climate_disclosure_2026.json"
SHA256 = "650c7c27542830d03ad81946ad1d2ffcd362e65ad164685165c4412c59eda7d2"
URL = (
    "https://www.kma.or.kr/usrs/eduRegMgnt/eduRegInfoDetailForm.do?"
    "CRSCD=&CRSSEQ_ID=129415&mkey=36333&p_crscd=&p_crsseq_id=129415&"
    "p_ctgry_id=565&p_edutype_cd=002&p_hmpgcd=30&p_view_type=S"
)
ISSUER = "(사)한국능률협회"
QUALIFICATION_ID = "P:2025-007288"
SOURCE_ID = "kma-climate-disclosure-2026-dec"
EXAM_DAY = "2026-12-11"


def validate_raw() -> None:
    content = RAW.read_bytes()
    if hashlib.sha256(content).hexdigest() != SHA256:
        raise ValueError("Reviewed KMA page bytes changed")
    text = BeautifulSoup(content.decode("utf-8"), "html.parser").get_text(" ", strip=True)
    required = (
        "기후공시 전문가 자격 과정", "2026-12-10 ~ 2026-12-11",
        "2일차", "기후공시전문가 자격시험", "2025-007288",
    )
    if not all(needle in text for needle in required):
        raise ValueError("KMA course date, second-day test or registration missing")
    exam_at = text.index("기후공시전문가 자격시험")
    day_at = text.rfind("2일차", 0, exam_at)
    if day_at < 0 or exam_at - day_at > 1500:
        raise ValueError("Cannot tie the test to the second course day")


def current_identity(connection: sqlite3.Connection) -> dict:
    connection.row_factory = sqlite3.Row
    found = connection.execute(
        "SELECT id,name,family,managing_body,status,registration_number "
        "FROM qualification WHERE id=?", (QUALIFICATION_ID,)
    ).fetchone()
    identity = dict(found) if found else None
    expected = {
        "id": QUALIFICATION_ID, "name": "기후공시전문가",
        "family": "private", "managing_body": ISSUER,
        "status": "등록완료", "registration_number": "2025-007288",
    }
    if identity != expected:
        raise ValueError(f"PQI registration identity changed: {identity}")
    return identity


def build_event() -> dict:
    event = empty_event(f"{SOURCE_ID}:{EXAM_DAY}", SOURCE_ID, 1,
                        "기후공시전문가", {"course_end": EXAM_DAY})
    event.update(
        source_record_id="CRSSEQ_ID=129415:day2",
        source_record_url=URL,
        qualification_id=QUALIFICATION_ID,
        qualification_type="등록민간자격",
        exam_title="기후공시 전문가 자격 과정 2일차 시험 (해당 교육 수강자 대상)",
        exam_kind="교육연계 검정",
        phase="unspecified",
        phase_raw="시간표에 자격시험 1시간 표기, 필기 및 실기 미구분",
        schedule_year="2026",
        schedule_year_basis="official_KMA_course_timetable",
        exam_date_raw="2026-12-10~11 교육 과정의 2일차 자격시험 1시간",
        exam_start=EXAM_DAY,
        exam_end=EXAM_DAY,
    )
    return event


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    validate_raw()
    with sqlite3.connect(args.database, timeout=30) as connection:
        identity = current_identity(connection)
        if args.do_import:
            connection.execute("PRAGMA foreign_keys=ON")
            with connection:
                upsert_source(connection, {
                    "id": SOURCE_ID,
                    "title": "한국능률협회 2026년 12월 기후공시 전문가 자격 과정",
                    "provider": ISSUER,
                    "source_url": URL,
                    "raw_path": str(RAW.relative_to(ROOT)).replace("\\", "/"),
                    "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
                    "source_modified_at": None,
                    "sha256": SHA256,
                    "rows": 1,
                })
                connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
                connection.execute(INSERT_EVENT, build_event())
            if connection.execute("SELECT COUNT(*) FROM exam_event WHERE source_id=?",
                                  (SOURCE_ID,)).fetchone()[0] != 1:
                raise ValueError("Expected one KMA course-linked exam")
    AUDIT.write_text(json.dumps({
        "checked_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "qualification": identity,
        "official_url": URL,
        "raw_path": str(RAW.relative_to(ROOT)).replace("\\", "/"),
        "sha256": SHA256,
        "education_days": ["2026-12-10", "2026-12-11"],
        "exam_day": EXAM_DAY,
        "reason": "The official timetable puts a one-hour qualification exam on course day 2.",
        "limit": "This is a course-linked test for eligible attendees; the page does not specify written/practical phase or a general registration window.",
        "imported": args.do_import,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": 1, "exam_start": EXAM_DAY}))


if __name__ == "__main__":
    main()
