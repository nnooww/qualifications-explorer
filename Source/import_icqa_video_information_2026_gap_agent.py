"""Backfill three official 2026 영상정보관리사 exams missing from the catalog.

The 2026 fourth round was already saved from its own official notice. Running
without --import validates the frozen issuer page and writes an audit only.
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

from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw/icqa_video_information_2026_20261206_gap_agent.html"
AUDIT = ROOT / "audit_icqa_video_information_2026_gap_agent.json"
SHA256 = "b4341c5c1a89f8216f7653a6121cef418026f852dc5ed05d317fa51bf89037f1"
URL = "https://exam.icqa.or.kr/cn/page/vi"
SOURCE_ID = "icqa-video-information-2026-gap-agent"
QID = "P:2021-002652"
IDENTITY = ("영상정보관리사", "(사)한국정보통신자격협회", "등록완료",
            "2021-002652", "공인", "Y")
HEADERS = ["회수", "등급", "과목", "접수기간", "수검일자", "합격발표", "검정예정지역"]


def official_rows() -> list[dict]:
    body = RAW.read_bytes()
    if hashlib.sha256(body).hexdigest() != SHA256:
        raise ValueError("Frozen issuer page changed")
    soup = BeautifulSoup(body, "html.parser")
    text = soup.get_text(" ", strip=True)
    if "등록번호 : 2021-002652" not in text or "영상정보관리사" not in text:
        raise ValueError("Issuer page does not prove the exact registration")
    found = []
    for table in soup.find_all("table"):
        rows = [[cell.get_text(" ", strip=True) for cell in tr.find_all(["th", "td"])]
                for tr in table.find_all("tr")]
        if rows and rows[0] == HEADERS and len(rows) == 5:
            found.append(rows[1:])
    if len(found) != 1:
        raise ValueError("Expected one four-round 영상정보관리사 schedule")
    result = []
    for number, cells in enumerate(found[0], 1):
        if len(cells) != 7 or cells[:3] != [f"2026년 제{number:02d}회", "-", "통합"]:
            raise ValueError(f"Unexpected issuer round: {cells}")
        dates = re.fullmatch(r"(2026-\d\d-\d\d)~\s*(2026-\d\d-\d\d)", cells[3])
        if not dates or not re.fullmatch(r"2026-\d\d-\d\d", cells[4]) or not re.fullmatch(
                r"2026-\d\d-\d\d", cells[5]):
            raise ValueError(f"Unexpected issuer dates: {cells}")
        result.append({
            "round_number": number,
            "registration_start": dates.group(1),
            "registration_end": dates.group(2),
            "exam_date": cells[4],
            "result_date": cells[5],
            "region": cells[6],
            "official_cells": cells,
        })
    if result[3] != {
            "round_number": 4,
            "registration_start": "2026-11-03",
            "registration_end": "2026-11-06",
            "exam_date": "2026-12-06",
            "result_date": "2026-12-15",
            "region": "서울,인천,수원,대전,대구,부산,광주,제주",
            "official_cells": found[0][3],
    }:
        raise ValueError("Already stored fourth round changed")
    return result


def make_event(row: dict) -> dict:
    number = row["round_number"]
    event = empty_event(f"{SOURCE_ID}:round{number}", SOURCE_ID, number,
                        "영상정보관리사", row)
    event.update(
        source_record_id=f"2021-002652:2026:{number}",
        source_record_url=URL,
        qualification_id=QID,
        qualification_type="등록 민간자격",
        exam_title=f"2026년 제{number}회 영상정보관리사 필기 및 실기 통합",
        exam_kind="정기시험",
        round_label=f"제{number}회",
        phase="unspecified",
        phase_raw="필기 및 실기 통합",
        schedule_year="2026",
        schedule_year_basis="official_issuer_calendar",
        registration_start=row["registration_start"],
        registration_end=row["registration_end"],
        online_registration_raw=row["official_cells"][3],
        online_registration_start=row["registration_start"],
        online_registration_end=row["registration_end"],
        exam_date_raw=row["exam_date"],
        exam_start=row["exam_date"],
        exam_end=row["exam_date"],
        result_date=row["result_date"],
        exam_location=row["region"],
    )
    return event


def import_rows(connection: sqlite3.Connection, rows: list[dict]) -> None:
    identity = connection.execute(
        "SELECT name,managing_body,status,registration_number,accredited,grade_accredited "
        "FROM qualification WHERE id=?", (QID,),
    ).fetchone()
    if identity != IDENTITY or len(rows) != 4:
        raise ValueError("Catalog qualification identity or issuer calendar changed")
    annual = connection.execute(
        "SELECT annual_reported_count FROM private_acquisition_evidence "
        "WHERE qualification_id=? AND period_year=2025", (QID,),
    ).fetchone()
    if annual is None or annual[0] < 1001:
        raise ValueError("Issuer's qualification does not meet the saved acquisition threshold")
    existing = connection.execute(
        "SELECT registration_start,registration_end,exam_start,result_date "
        "FROM exam_event WHERE qualification_id=? AND source_id='icqa-2026-december'",
        (QID,),
    ).fetchall()
    if existing != [("2026-11-03", "2026-11-06", "2026-12-06", "2026-12-15")]:
        raise ValueError("Separately sourced fourth round changed")
    missing = rows[:3]
    for row in missing:
        duplicate = connection.execute(
            "SELECT 1 FROM exam_event WHERE qualification_id=? AND exam_start=? "
            "AND source_id<>? LIMIT 1", (QID, row["exam_date"], SOURCE_ID),
        ).fetchone()
        if duplicate:
            raise ValueError(f"Official exam already saved elsewhere: {row['exam_date']}")
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "2026년 영상정보관리사 제1회~제4회 검정일정",
            "provider": "(사)한국정보통신자격협회",
            "source_url": URL,
            "raw_path": RAW.relative_to(ROOT).as_posix(),
            "retrieved_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
            "source_modified_at": None,
            "sha256": SHA256,
            "rows": len(missing),
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, [make_event(row) for row in missing])
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("Backfill violates foreign keys")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    rows = official_rows()
    if args.do_import:
        with sqlite3.connect(args.database, timeout=60) as connection:
            import_rows(connection, rows)
    audit = {
        "checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "imported": args.do_import,
        "qualification_id": QID,
        "registration_number": "2021-002652",
        "official_source_url": URL,
        "raw_path": RAW.relative_to(ROOT).as_posix(),
        "sha256": SHA256,
        "official_round_count": len(rows),
        "already_saved_round": 4,
        "imported_rounds": rows[:3],
        "future_2027_limit": "This exact issuer table lists 2026 rounds only; no 2027 date is inferred.",
    }
    AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "historical_events": 3,
                      "future_2027_events": 0}, ensure_ascii=False))


if __name__ == "__main__":
    main()
