"""Import the fourth 2026 marina vessel mechanic exam from the issuer poster.

The notice is an image. Its dates were transcribed visually, then pinned to the
saved original image SHA so a future change cannot silently alter this import.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
RAW = ROOT / "raw" / "marina_mechanic_2026_notice.jpg"
AUDIT = ROOT / "audit_marina_mechanic_dec_2026.json"
SOURCE_ID = "marina-mechanic-2026-round-4"
NOTICE_URL = "https://marinetech.kr/system/bbs/notice/detail.do?bbsSeq=1445"
IMAGE_URL = "https://marinetech.kr/storage/image/custom/1/2026-마리나선박-정비사-공지_실기교육_공고_청년_-002.jpg"
SHA256 = "68b7f28a19013f316344c5159bf0dcadbce01dcb41c1188afe3013e1f6ac8e9f"
QID = "NP:마리나선박정비사"


def events() -> list[dict]:
    if hashlib.sha256(RAW.read_bytes()).hexdigest() != SHA256:
        raise ValueError("Marina issuer image has changed; inspect manually")
    if date(2026, 12, 19).weekday() != 5:
        raise ValueError("Poster weekday mismatch")
    result = []
    for line_number, (phase, phase_raw) in enumerate(
        (("written", "1차 필기 오전"),
         ("practical", "2차 실기 오후")), 1
    ):
        event = empty_event(
            f"{SOURCE_ID}:{phase}", SOURCE_ID, line_number, "마리나선박정비사",
            {"poster_url": IMAGE_URL, "poster_sha256": SHA256,
             "round": 4, "registration": "2026-11-23 10:00~2026-12-11 17:00",
             "exam": "2026-12-19", "phase": phase_raw,
             "eligibility": "선외기/선내기/FRP선체 교육수강 완료자",
             "warning": "시험장 운영 사정으로 취소/변경 가능"},
        )
        event.update(
            source_record_id=f"MARINATECH:2026:4:{phase}",
            source_record_url=NOTICE_URL,
            qualification_id=QID, qualification_type="국가전문자격",
            exam_title=f"2026년 제4회 마리나선박정비사 검정시험 {phase_raw}",
            exam_kind="마리나선박정비사 검정시험", round_label="제4회",
            phase=phase, phase_raw=phase_raw,
            schedule_year="2026", schedule_year_basis="official_annual_poster",
            registration_start="2026-11-23", registration_end="2026-12-11",
            online_registration_raw="2026-11-23 10:00~2026-12-11 17:00",
            online_registration_start="2026-11-23",
            online_registration_end="2026-12-11",
            exam_date_raw="2026-12-19 (토), 필기 오전/실기 오후",
            exam_start="2026-12-19", exam_end="2026-12-19",
            exam_location="인천/부산 폴리텍대학, 목포 해양대학교, 천안 남서울대학교 (고사장별 확인)",
        )
        result.append(event)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    entries = events()
    report = {
        "source_id": SOURCE_ID, "official_notice": NOTICE_URL,
        "official_poster": IMAGE_URL, "poster_sha256": SHA256,
        "qualification_id": QID, "event_count": len(entries),
        "registration": "2026-11-23 10:00~2026-12-11 17:00",
        "exam_date": "2026-12-19",
        "phases": ["1차 필기 오전", "2차 실기 오후"],
        "eligibility": "선외기/선내기/FRP선체 자격교육 수강 완료자",
        "caveat": "공식 이미지 공고를 육안 전사했다. 운영 사정에 따른 일정/시험장 변경 가능. 실기는 필기 합격 후 응시 가능. 이미지에 개별 정확 시각은 없으므로 오전 09:00/오후 13:00은 넣지 않아야 한다.",
        "applied": args.apply,
    }
    if args.apply:
        with sqlite3.connect(DB, timeout=30) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            if connection.execute("SELECT id,name,family FROM qualification WHERE id=?", (QID,)).fetchone() != (QID, "마리나선박정비사", "national_professional"):
                raise ValueError("Marina qualification identity mismatch")
            with connection:
                upsert_source(connection, {
                    "id": SOURCE_ID,
                    "title": "2026년 마리나선박 정비사 자격교육 검정시험 공고",
                    "provider": "해양수산부/마리나선박정비사자격증관리시스템",
                    "source_url": NOTICE_URL,
                    "raw_path": str(RAW.relative_to(ROOT)).replace("\\", "/"),
                    "retrieved_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
                    "source_modified_at": "2025-12-18", "sha256": SHA256,
                    "rows": len(entries),
                })
                connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
                connection.executemany(INSERT_EVENT, entries)
    AUDIT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
