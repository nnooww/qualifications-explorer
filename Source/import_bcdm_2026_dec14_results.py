"""Import the two 2026 enterprise disaster manager exams with December results.

The default invocation validates archived official notices and writes an audit
without changing the catalog. Pass ``--import`` to add the two verified events.
"""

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
DATABASE = ROOT / "catalog.sqlite3"
AUDIT = ROOT / "audit_bcdm_2026_dec14_results.json"
QID = "NP:기업재난관리사"
NAME = "기업재난관리사"
BODY = "기업재해경감협회"
KST = timezone(timedelta(hours=9))
LISTING = {
    "url": "https://www.bcdm.or.kr/examinfo/edmApplication.asp",
    "path": ROOT / "raw/bcdm_2026_dec14_listing.html",
    "sha256": "9c3f07996a644cf54f031457ca878bfc7f8c7ac125c28b52bc67b10613ae5046",
}
NOTICES = (
    {
        "source_id": "bcdm-enterprise-disaster-2026-practice-51",
        "url": "https://www.bcdm.or.kr/examinfo/announce.asp?Ls_Mode=view&Ls_Page=1&Ls_UniqNum=20261021124616",
        "path": ROOT / "raw/bcdm_2026_dec14_practice.html",
        "sha256": "226aedc9dd4f1599b0e5233058bcf98362c8406e8eb76efc02ef7b89065e6bcb",
        "notice_number": "2026-1334",
        "round": "제51회",
        "grade": "실무분야",
        "listing_grade": "실무분야",
        "exam_time": "10:00~11:40",
        "official_exam_cell": "11.21( 토 ) 10:00~11:40(100‘) ※ 09:50 까지 입실 완료",
    },
    {
        "source_id": "bcdm-enterprise-disaster-2026-accreditation-19",
        "url": "https://www.bcdm.or.kr/examinfo/announce.asp?Ls_Mode=view&Ls_Page=1&Ls_UniqNum=20261021124752",
        "path": ROOT / "raw/bcdm_2026_dec14_accreditation.html",
        "sha256": "bbb923b171efb1c2e53dafb8dbf1eddbd094a7d587a8835530639838493badf5",
        "notice_number": "2026-1335",
        "round": "제19회",
        "grade": "우수기업 인증평가분야",
        "listing_grade": "인증분야",
        "exam_time": "10:00~12:00",
        "official_exam_cell": "11.21( 토 ) 10:00~12:00 ※ 9:50 까지 입실 완료",
    },
)
REGISTRATION_CELL = "11.2( 월 )~11.16( 월 ) ※ 11 월 16 일 18:00 까지"
RESULT_CELL = "12.14( 월 ) ※ 10:00 이후"
LOCATION_CELL = "성동공업 고등학교"


def read_snapshot(source: dict) -> BeautifulSoup:
    raw = source["path"].read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != source["sha256"]:
        raise ValueError(f"Official BCDM page SHA-256 changed: {source['path'].name}: {digest}")
    return BeautifulSoup(raw, "html.parser")


def table_rows(table) -> list[tuple[str, ...]]:
    return [
        tuple(cell.get_text(" ", strip=True) for cell in row.find_all(["th", "td"], recursive=False))
        for row in table.find_all("tr")
        if row.find("td")
    ]


def validate_sources() -> dict[str, tuple[str, ...]]:
    listing = read_snapshot(LISTING)
    listing_tables = listing.find_all("table")
    if len(listing_tables) != 1:
        raise ValueError("BCDM current exam listing table count changed")
    listing_rows = table_rows(listing_tables[0])
    official_rows = {}
    for notice in NOTICES:
        expected = (
            notice["listing_grade"],
            f"2026년도 {notice['round'][1:]}차",
            "2026-11-21", "2026-12-14", "",
        )
        if listing_rows.count(expected) != 1:
            raise ValueError(f"BCDM listing does not match {notice['round']} {notice['grade']}")
        page = read_snapshot(notice)
        page_text = page.get_text(" ", strip=True)
        if notice["notice_number"] not in page_text:
            raise ValueError(f"Ministry notice number missing: {notice['notice_number']}")
        if "2026 년 10 월 20 일" not in page_text:
            raise ValueError("Ministry notice date changed")
        tables = page.find_all("table")
        expected_row = (
            f"제 {notice['round'][1:-1]} 회 기업재난관리사 인증시험 ( 재해경감활동 실무분야 )"
            if notice["listing_grade"] == "실무분야" else
            f"제 {notice['round'][1:-1]} 회 기업재난관리사 인증시험 ( 우수기업 인증평가분야 )",
            REGISTRATION_CELL,
            notice["official_exam_cell"],
            LOCATION_CELL,
            RESULT_CELL,
        )
        if len(tables) != 1 or table_rows(tables[0]).count(expected_row) != 1:
            raise ValueError(f"BCDM {notice['round']} exact exam row changed")
        official_rows[notice["source_id"]] = expected_row
    return official_rows


def build_events() -> list[dict]:
    official_rows = validate_sources()
    events = []
    for notice in NOTICES:
        raw = {
            "ministry_notice": f"행정안전부 공고 제{notice['notice_number']}호",
            "notice_dated": "2026-10-20",
            "grade": notice["grade"],
            "registration_time": "09:00~18:00",
            "exam_time": notice["exam_time"],
            "result_time": "10:00 이후",
            "official_notice_row": official_rows[notice["source_id"]],
            "official_listing_url": LISTING["url"],
        }
        event = empty_event(
            f"{notice['source_id']}:exam", notice["source_id"], 1, NAME, raw,
        )
        event.update(
            source_record_id=f"MOIS-{notice['notice_number']}",
            source_record_url=notice["url"],
            qualification_id=QID,
            qualification_type="국가전문자격",
            exam_title=f"2026년 {notice['round']} 기업재난관리사 {notice['grade']} 인증시험",
            exam_kind="인증시험",
            round_label=f"{notice['round']}, {notice['grade']}",
            phase="unspecified",
            phase_raw=f"{notice['grade']} 인증시험",
            schedule_year="2026",
            schedule_year_basis="official_exam_announcement",
            registration_start="2026-11-02",
            registration_end="2026-11-16",
            online_registration_raw="2026-11-02 09:00 ~ 2026-11-16 18:00",
            online_registration_start="2026-11-02",
            online_registration_end="2026-11-16",
            exam_date_raw=f"2026-11-21 {notice['exam_time']}",
            exam_start="2026-11-21",
            exam_end="2026-11-21",
            exam_start_time="10:00",
            exam_location="성동공업고등학교 (서울 중구 다산로 290)",
            result_date="2026-12-14",
        )
        events.append(event)
    return events


def verify_catalog(connection: sqlite3.Connection, events: list[dict]) -> None:
    identity = connection.execute(
        "SELECT id,family,name,managing_body FROM qualification WHERE id=?", (QID,),
    ).fetchone()
    expected = (QID, "national_professional", NAME, BODY)
    if identity != expected:
        raise ValueError(f"Enterprise disaster manager identity changed: {identity}")
    for event in events:
        duplicate = connection.execute(
            """SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=?
               AND round_label=? AND source_id<>?""",
            (QID, event["exam_start"], event["round_label"], event["source_id"]),
        ).fetchone()
        if duplicate:
            raise ValueError(f"Exam already recorded by another source: {duplicate[0]}")


def import_events(connection: sqlite3.Connection, events: list[dict]) -> dict:
    verify_catalog(connection, events)
    total_before = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
    old_count = connection.execute(
        "SELECT COUNT(*) FROM exam_event WHERE source_id IN (?, ?)",
        tuple(notice["source_id"] for notice in NOTICES),
    ).fetchone()[0]
    with connection:
        for notice in NOTICES:
            upsert_source(connection, {
                "id": notice["source_id"],
                "title": f"2026년 {notice['round']} 기업재난관리사 {notice['grade']} 인증시험 시행공고",
                "provider": "행정안전부/기업재해경감협회",
                "source_url": notice["url"],
                "raw_path": str(notice["path"].relative_to(ROOT)).replace("\\", "/"),
                "retrieved_at_kst": datetime.fromtimestamp(notice["path"].stat().st_mtime, KST).isoformat(timespec="seconds"),
                "source_modified_at": "2026-10-21",
                "sha256": notice["sha256"],
                "rows": 1,
            })
            connection.execute("DELETE FROM exam_event WHERE source_id=?", (notice["source_id"],))
        connection.executemany(INSERT_EVENT, events)
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise ValueError(f"Foreign-key violation: {violations[:3]}")
        total_after = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
        if total_after != total_before - old_count + len(events):
            raise ValueError("Unexpected exam event count change")
    return {
        "events_before": total_before,
        "events_after": total_after,
        "replaced_source_events": old_count,
        "unrelated_events_unchanged": True,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DATABASE)
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    events = build_events()
    if args.do_import:
        with sqlite3.connect(args.database, timeout=60) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            outcome = import_events(connection, events)
    else:
        with sqlite3.connect(f"file:{args.database}?mode=ro", uri=True) as connection:
            verify_catalog(connection, events)
            existing = connection.execute(
                "SELECT COUNT(*) FROM exam_event WHERE source_id IN (?, ?)",
                tuple(notice["source_id"] for notice in NOTICES),
            ).fetchone()[0]
        outcome = None
    audit = {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "qualification_id": QID,
        "official_exam_listing_url": LISTING["url"],
        "raw_listing_path": str(LISTING["path"].relative_to(ROOT)).replace("\\", "/"),
        "listing_sha256": LISTING["sha256"],
        "events": [
            {
                "round_label": event["round_label"],
                "notice_url": event["source_record_url"],
                "notice_number": json.loads(event["raw_payload_json"])["ministry_notice"],
                "raw_notice_path": str(notice["path"].relative_to(ROOT)).replace("\\", "/"),
                "notice_sha256": notice["sha256"],
                "registration_start": event["registration_start"],
                "registration_end": event["registration_end"],
                "exam_start": event["exam_start"],
                "exam_time": json.loads(event["raw_payload_json"])["exam_time"],
                "result_date": event["result_date"],
                "result_time": "10:00 이후",
            }
            for notice, event in zip(NOTICES, events)
        ],
        "database_writes_this_run": len(events) if args.do_import else 0,
        "database_source_events_before_run": outcome["replaced_source_events"] if outcome else existing,
        "imported_this_run": args.do_import,
        "outcome": outcome,
    }
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events), "outcome": outcome}, ensure_ascii=False))


if __name__ == "__main__":
    main()
