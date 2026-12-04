"""Audit and optionally import the restricted 2027 water-manager grade-3 exam.

The ordinary grade-3 written exam has ceased. This single 2027 second-stage
special exam is only for eligible first-stage passers of rounds 37 through 40.
The default invocation writes an audit only; ``--import`` updates a catalog.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from pypdf import PdfReader

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "catalog.sqlite3"
AUDIT = ROOT / "audit_qnet_water_grade3_special_2027.json"
KST = timezone(timedelta(hours=9))
SOURCE = {
    "id": "qnet-water-grade3-special-2027",
    "title": "2027년도 제41~43회 정수시설운영관리사 자격시험 시행계획 공고 제2026-187호",
    "url": "https://www.q-net.or.kr/man004.do?ARTL_SEQ=5282727&BOARD_ID=Q001&gId=54&gSite=L&id=man00402",
    "path": ROOT / "raw/qnet_2027_water_manager_official_2026_187.pdf",
    "sha256": "ff27afebcd6a1281a90b8e78b2d4544d15e487e3c76b174bc8086626f074d2ef",
    "attachment_id": "2271841",
}
QUALIFICATION_ID = "NP:정수시설운영관리사"
QUALIFICATION_NAME = "정수시설운영관리사"
GRADE_NAME = "정수시설운영관리사3급"
HIDDEN_GRADE_ID = "QN:S:9741"
ELIGIBILITY = "제37~40회 3급 1차 합격자 중 면제기간이 남은 사람만 응시"
EVENT_ID = f"{SOURCE['id']}:42-special-second"


def official_special_exam_row() -> dict:
    raw = SOURCE["path"].read_bytes()
    actual = hashlib.sha256(raw).hexdigest()
    if actual != SOURCE["sha256"] or not raw.startswith(b"%PDF-"):
        raise ValueError(f"Official Q-Net PDF changed: {actual}")
    reader = PdfReader(SOURCE["path"])
    page1 = reader.pages[0].extract_text()
    page2 = reader.pages[1].extract_text()
    if not all(phrase in page1 for phrase in (
        "2027년도", "정수시설운영관리사", "3급 검정형 자격시험 폐지",
        "3급 제2차 특별시험",
    )):
        raise ValueError("Q-Net grade-3 route-change statement absent")
    section = page2.split("2027년 3급 2차 특별시험에 관한 안내", 1)[-1].split(
        "2. 시험일정 및 시행지역", 1,
    )[0]
    if section == page2 or "제37회~제40회 정수시설운영관리사 3급 1차 시험 합격자" not in section:
        raise ValueError("Restricted eligibility not verifiable in official PDF")
    if "제42회" not in section or "2028년도 특별시험" not in section:
        raise ValueError("2027 special round not verifiable")
    row = section.split("제42회", 1)[1].split("※ 원서접수기간", 1)[0]
    compact = re.sub(r"\s+", "", row)
    tokens = ("5.10.(월)", "5.14.(금)", "6.3.(목)", "6.4.(금)",
              "서울,부산,광주,대전", "6.12.(토)", "8.18.(수)")
    positions = [compact.find(token) for token in tokens]
    if -1 in positions or positions != sorted(positions):
        raise ValueError(f"Q-Net restricted 2027 date row changed: {positions}")
    if date(2027, 5, 10).weekday() != 0 or date(2027, 6, 12).weekday() != 5:
        raise ValueError("Q-Net weekday/date interpretation inconsistent")
    return {"official_row": row, "pdf_page": 2,
            "eligible_from_rounds": [37, 38, 39, 40], "one_special_exam_in_2027": True}


def build_events() -> list[dict]:
    evidence = official_special_exam_row()
    event = empty_event(EVENT_ID, SOURCE["id"], 2, QUALIFICATION_NAME, evidence)
    event.update(
        source_record_id="QNET-2027-WATER-GRADE3-R42-SECOND-SPECIAL",
        source_record_url=SOURCE["url"],
        qualification_id=QUALIFICATION_ID,
        qualification_type="국가전문자격",
        exam_title=f"2027년 제42회 {GRADE_NAME} 2차 특별시험 ({ELIGIBILITY})",
        exam_kind="기존 1차 합격자 한정 특별시험",
        round_label=f"제42회 3급 2차 특별시험, {ELIGIBILITY}",
        phase="unspecified",
        phase_raw="2차 특별시험 (주관식)",
        schedule_year="2027",
        schedule_year_basis="qnet_2027_official_special_exam_notice",
        registration_start="2027-05-10",
        registration_end="2027-05-14",
        online_registration_raw="정기 접수 2027.5.10.(월) 09:00~5.14.(금) 18:00",
        online_registration_start="2027-05-10",
        online_registration_end="2027-05-14",
        exam_date_raw="2027.6.12.(토)",
        exam_start="2027-06-12",
        exam_end="2027-06-12",
        exam_location="서울, 부산, 광주, 대전",
        result_date="2027-08-18",
    )
    return [event]


def verify_catalog(connection: sqlite3.Connection, events: list[dict]) -> None:
    identity = connection.execute(
        "SELECT id,name,family FROM qualification WHERE id=?", (QUALIFICATION_ID,),
    ).fetchone()
    expected = (QUALIFICATION_ID, QUALIFICATION_NAME, "national_professional")
    if identity != expected:
        raise ValueError(f"Q-Net grade-3 catalog identity changed: {identity}")
    # This same date has the ordinary grade-1/2 exams on the parent record.
    # Only another grade-3 special event would be a duplicate.
    duplicates = connection.execute(
        """SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=?
           AND source_id<>? AND (exam_title LIKE '%3급%특별시험%'
           OR round_label LIKE '%3급%특별시험%')""",
        (QUALIFICATION_ID, events[0]["exam_start"], SOURCE["id"]),
    ).fetchall()
    if duplicates:
        raise ValueError(f"Same special exam may already be stored: {duplicates}")


def import_events(connection: sqlite3.Connection, events: list[dict]) -> dict:
    verify_catalog(connection, events)
    before = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
    old = connection.execute("SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE["id"],)).fetchone()[0]
    with connection:
        upsert_source(connection, {
            "id": SOURCE["id"], "title": SOURCE["title"],
            "provider": "한국산업인력공단", "source_url": SOURCE["url"],
            "raw_path": str(SOURCE["path"].relative_to(ROOT)).replace("\\", "/"),
            "retrieved_at_kst": datetime.fromtimestamp(SOURCE["path"].stat().st_mtime, KST).isoformat(timespec="seconds"),
            "source_modified_at": "2026-11-20", "sha256": SOURCE["sha256"], "rows": 1,
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE["id"],))
        connection.executemany(INSERT_EVENT, events)
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("Foreign-key violation after Q-Net special-exam import")
        after = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
        if after != before - old + len(events):
            raise ValueError("Unexpected event count change")
    return {"events_before": before, "events_after": after,
            "replaced_source_events": old, "unrelated_events_unchanged": True}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DATABASE)
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    evidence = official_special_exam_row()
    events = build_events()
    if args.do_import:
        with sqlite3.connect(args.database, timeout=60) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            outcome = import_events(connection, events)
            existing = outcome["replaced_source_events"]
    else:
        with sqlite3.connect(f"file:{args.database}?mode=ro", uri=True) as connection:
            verify_catalog(connection, events)
            existing = connection.execute(
                "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE["id"],),
            ).fetchone()[0]
        outcome = None
    audit = {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "official_source": {
            "publisher": "한국산업인력공단", "notice_number": "2026-187",
            "notice_date": "2026-11-20", "url": SOURCE["url"],
            "pdf_attachment_id": SOURCE["attachment_id"],
            "raw_path": str(SOURCE["path"].relative_to(ROOT)).replace("\\", "/"),
            "sha256": SOURCE["sha256"], "evidence": evidence,
        },
        "qualification_id": QUALIFICATION_ID,
        "hidden_grade_record_id": HIDDEN_GRADE_ID,
        "visible_parent_record_reason": "3급 개별 자격 레코드는 미운영 상태로 검색에서 숨김. 1·2급 일반 시험과 다른 3급 제한 특별시험을 현재 검색 가능한 공통 자격 레코드에 명시적으로 연결함.",
        "qualification_not_abolished": "3급 자격은 양성과정 이수형으로 존속. 일반 검정형 1차는 폐지됐지만 기존 1차 합격자 대상 2차 특별시험은 2027년에 1회 시행.",
        "eligibility_limit": ELIGIBILITY,
        "vacant_seat_registration": {"start": "2027-06-03", "end": "2027-06-04"},
        "events": [{key: event[key] for key in (
            "qualification_id", "exam_title", "exam_kind", "round_label", "phase_raw",
            "registration_start", "registration_end", "exam_start", "exam_location", "result_date",
        )} for event in events],
        "database_source_events_before_run": existing,
        "database_writes_this_run": len(events) if args.do_import else 0,
        "imported_this_run": args.do_import,
        "outcome": outcome,
    }
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events), "outcome": outcome}, ensure_ascii=False))


if __name__ == "__main__":
    main()
