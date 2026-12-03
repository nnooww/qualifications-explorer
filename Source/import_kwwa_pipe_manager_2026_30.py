"""Import the 30th pipe-network manager course assessment from KWWA."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
HTML = ROOT / "raw" / "kwwa_pipe_manager_2026_30_notice.html"
AUDIT = ROOT / "audit_kwwa_pipe_manager_2026_30.json"
SOURCE_ID = "kwwa-pipe-manager-2026-30"
SOURCE_URL = "https://pro.kwwa.or.kr/pipe12/cs/noticeDetail/6053"
EXPECTED_SHA256 = "c4311a69d82258342028e144b3bb1274c47e6a33d92612ab86f2ebd97050d375"
QUALIFICATION_ID = "NP:상수도관망시설운영관리사"


def official_row() -> dict:
    raw = HTML.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED_SHA256:
        raise ValueError("Official KWWA notice changed; review its dates")
    page = BeautifulSoup(raw, "html.parser")
    text = page.get_text(" ", strip=True)
    if not all(token in text for token in (
        "제30회 상수도관망시설운영관리사 양성과정 이수평가",
        "2026-11-13", "한국상하수도협회장",
        "양성과정 집체교육을 수료한 자", "지필시험",
    )):
        raise ValueError("Unexpected KWWA qualification, issuer, or applicant scope")
    schedules = [table.get_text(" ", strip=True) for table in page.select("table")
                 if "응시원서 접수" in table.get_text(" ", strip=True)
                 and "합격자 발표" in table.get_text(" ", strip=True)]
    if len(schedules) != 1:
        raise ValueError("Expected one official assessment schedule table")
    normalized = re.sub(r"\s+", "", schedules[0])
    match = re.fullmatch(
        r"응시원서접수평가시험합격자발표"
        r"(11)\.(16)\.\(월\)10:00[～~](11)\.(22)\.\(일\)24:00"
        r"(12)\.(5)\.\(토\)(12)\.(21)\.\(월\)14:00",
        normalized,
    )
    if not match:
        raise ValueError(f"Unexpected official KWWA timetable: {normalized!r}")
    months_and_days = tuple(int(part) for part in match.groups())
    row = {
        "registration_start": date(2026, *months_and_days[0:2]).isoformat(),
        "registration_end": date(2026, *months_and_days[2:4]).isoformat(),
        "exam_date": date(2026, *months_and_days[4:6]).isoformat(),
        "result_date": date(2026, *months_and_days[6:8]).isoformat(),
        "scope": "양성과정 집체교육 수료자 대상",
    }
    if not (row["registration_end"] < row["exam_date"] < row["result_date"]):
        raise ValueError("Invalid KWWA date order")
    return row


def catalog_identity(connection: sqlite3.Connection) -> None:
    identity = connection.execute(
        "SELECT id,name,family,status,managing_body FROM qualification WHERE id=?",
        (QUALIFICATION_ID,),
    ).fetchone()
    if identity != (QUALIFICATION_ID, "상수도관망시설운영관리사", "national_professional",
                    None, "한국상하수도협회"):
        raise ValueError(f"KWWA qualification identity changed: {identity}")
    if connection.execute(
        "SELECT 1 FROM exam_event WHERE qualification_id=? AND exam_start=? "
        "AND source_id<>? LIMIT 1", (QUALIFICATION_ID, "2026-12-05", SOURCE_ID),
    ).fetchone():
        raise ValueError("Another source already describes this KWWA assessment")


def build_event(row: dict) -> dict:
    event = empty_event(f"{SOURCE_ID}:1", SOURCE_ID, 1,
                        "상수도관망시설운영관리사", row)
    event.update(
        source_record_id="6053:round-30", source_record_url=SOURCE_URL,
        qualification_id=QUALIFICATION_ID, qualification_type="국가전문자격",
        exam_title="제30회 상수도관망시설운영관리사 양성과정 이수평가",
        exam_kind="양성과정 이수평가", round_label="제30회",
        phase="written", phase_raw="지필시험",
        schedule_year="2026", schedule_year_basis="official_issuer_notice",
        registration_start=row["registration_start"],
        registration_end=row["registration_end"],
        online_registration_raw="2026-11-16 10:00~2026-11-22 24:00",
        online_registration_start=row["registration_start"],
        online_registration_end=row["registration_end"],
        exam_date_raw="2026.12.5.(토)",
        exam_start=row["exam_date"], exam_end=row["exam_date"],
        exam_location="서울, 부산, 광주 중 접수 시 선택",
        result_date=row["result_date"],
    )
    return event


def import_event(connection: sqlite3.Connection, event: dict) -> None:
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "제30회 상수도관망시설운영관리사 양성과정 이수평가 시행계획",
            "provider": "한국상하수도협회", "source_url": SOURCE_URL,
            "raw_path": str(HTML.relative_to(ROOT)).replace("\\", "/"),
            "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
            "source_modified_at": "2026-11-13", "sha256": EXPECTED_SHA256,
            "rows": 1,
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.execute(INSERT_EVENT, event)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    row = official_row()
    with sqlite3.connect(args.database, timeout=60) as connection:
        catalog_identity(connection)
        event = build_event(row)
        if args.do_import:
            import_event(connection, event)
    args.audit_output.write_text(json.dumps({
        "source_url": SOURCE_URL, "source_sha256": EXPECTED_SHA256,
        "qualification_id": QUALIFICATION_ID, "row": row,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": 1}))


if __name__ == "__main__":
    main()
