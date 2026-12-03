"""Import the venue-specific December 2026 traffic safety manager exam dates."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import fitz

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
PDF = ROOT / "raw" / "kotsa_traffic_safety_2026.pdf"
AUDIT = ROOT / "audit_kotsa_traffic_safety_dec_2026.json"
SOURCE_ID = "kotsa-traffic-safety-2026-dec"
QID = "NP:교통안전관리자"
NOTICE = "https://lic.kotsa.or.kr/tsportal/board/view.do?board_idx=1469&manage_idx=11&menu_idx=10&viewPage=1"
PDF_URL = "https://lic.kotsa.or.kr/board/boardFile/download/11/1469/4458.do"
SHA256 = "98749b1a60a0aa0ffe5d99885230831dc781c12cf0b92121c7a34e232e26356c"
WEEKDAY = "월화수목금토일"

ROWS = [
    ("구로/수원/대전/대구/부산/광주/인천/춘천/전주/창원/울산", (20, 21, 22, 23, 24), "오전/오후 각 1회"),
    ("청주", (20, 21, 22, 23, 24), "20일 오후만, 평일 오전/오후 각 1회"),
    ("상주/제주", (20, 22, 24), "20일 오후만, 22/24일 오전/오후 각 1회"),
    ("화성", (22, 24), "22/24일 오전/오후 각 1회"),
]


def verify_pdf() -> None:
    if hashlib.sha256(PDF.read_bytes()).hexdigest() != SHA256:
        raise ValueError("Official TS traffic safety PDF changed")
    with fitz.open(PDF) as doc:
        if len(doc) != 7:
            raise ValueError("Unexpected TS traffic safety PDF page count")
        header = doc[0].get_text()
        schedule = doc[6].get_text()
    if "2026년 교통안전관리자 자격시험 안내" not in header:
        raise ValueError("TS PDF credential title absent")
    for marker in (
        "2026년 시험 운영일정", "12월\n21(월)~24(목)\n20(일)",
        "12월\n22(화), 24(목)\n20(일)\n22(화), 24(목)\n-",
        "청주 (1개소)", "상주, 제주 (2개소)", "화성 (1개소)",
    ):
        if marker not in schedule:
            raise ValueError(f"TS PDF December table changed: {marker}")


def events() -> list[dict]:
    verify_pdf()
    result = []
    for venue, days, note in ROWS:
        for day in days:
            exam = date(2026, 12, day)
            weekday = WEEKDAY[exam.weekday()]
            if (day == 20 and weekday != "일") or (day in (22, 24) and weekday not in ("화", "목")):
                raise ValueError("TS schedule weekday mismatch")
            slug = f"{venue}:{exam.isoformat()}"
            item = empty_event(
                f"{SOURCE_ID}:{slug}", SOURCE_ID, len(result) + 1, "교통안전관리자",
                {"pdf_url": PDF_URL, "pdf_sha256": SHA256, "pdf_page": 7,
                 "site_group": venue, "day": exam.isoformat(), "session_note": note,
                 "fields": "도로/철도/항공/항만/삭도",
                 "registration": "선착순; 온라인 시험일 7일 전 18:00까지 공석에 한함",
                 "notice": "연간 계획 및 좌석은 변경될 수 있음"},
            )
            item.update(
                source_record_id=f"TS:traffic-safety:2026:{slug}",
                source_record_url=PDF_URL,
                qualification_id=QID, qualification_type="국가전문자격",
                exam_title="2026년 교통안전관리자 자격시험 (도로/철도/항공/항만/삭도)",
                exam_kind="교통안전관리자 자격시험", round_label="2026년 12월",
                phase="written", phase_raw="CBT 필기시험",
                schedule_year="2026", schedule_year_basis="official_annual_notice",
                online_registration_raw="공석에 한해 시험일 7일 전 18:00까지",
                exam_date_raw=f"2026년 12월 {day}일 ({weekday}), {venue}: {note}",
                exam_start=exam.isoformat(), exam_end=exam.isoformat(),
                exam_location=venue + " 교통안전공단 시험장",
            )
            result.append(item)
    if len(result) != 15 or len({event["id"] for event in result}) != 15:
        raise ValueError("TS venue/day extraction incomplete")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    entries = events()
    report = {
        "source_id": SOURCE_ID, "official_notice": NOTICE, "official_pdf": PDF_URL,
        "pdf_sha256": SHA256, "qualification_id": QID,
        "event_rows": len(entries), "first_exam": "2026-12-20", "last_exam": "2026-12-24",
        "venue_groups": [{"venues": venues, "days": [f"2026-12-{day:02d}" for day in days],
                          "sessions": note} for venues, days, note in ROWS],
        "caveat": "The PDF covers five traffic safety manager fields in one credential. Sundays exclude Hwaseong; Cheongju, Sangju and Jeju are afternoon-only Sunday. Published calendar days are not guaranteed available seats; registration and changes must be checked on TS.",
        "applied": args.apply,
    }
    if args.apply:
        with sqlite3.connect(DB, timeout=30) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            if connection.execute("SELECT id,name,family FROM qualification WHERE id=?", (QID,)).fetchone() != (QID, "교통안전관리자", "national_professional"):
                raise ValueError("TS traffic safety credential identity mismatch")
            with connection:
                upsert_source(connection, {
                    "id": SOURCE_ID, "title": "2026년 교통안전관리자 자격시험 안내",
                    "provider": "한국교통안전공단", "source_url": PDF_URL,
                    "raw_path": str(PDF.relative_to(ROOT)).replace("\\", "/"),
                    "retrieved_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
                    "source_modified_at": "2026-01-16", "sha256": SHA256,
                    "rows": len(entries),
                })
                connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
                connection.executemany(INSERT_EVENT, entries)
    AUDIT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: report[key] for key in ("source_id", "qualification_id", "event_rows", "first_exam", "last_exam", "applied")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
