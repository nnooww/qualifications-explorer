"""Import two verified completed 2026 CPPG sittings missing from the catalog.

The official issuer calendar supplies the result dates; each issuer notice
independently proves the same registration number, exam and application dates.
Default mode validates sources only. Pass --import to modify a database.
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
QID = "P:2010-0516"
ISSUER = "(사)한국씨피오포럼"
SOURCE_ID = "cppg-2026-round47-48-it-agent"
CALENDAR_URL = "https://cpptest.or.kr/new/privacy/cpp3.php"
PQI_URL = "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=28532"
SOURCES = {
    "calendar": ("raw/cppg_2026_calendar_20261206_it_agent.html",
                 "83d8feb85e17b9e1a7b1f24b38748b93daa1ade424dfa3f4955023ceabc191a4"),
    "47": ("raw/cppg_2026_round47_20261206_it_agent.html",
           "2c5a72f1e8310e96ae4da69fcdcf6adbcebac9d099503bdb04128a540dd9e41a"),
    "48": ("raw/cppg_2026_round48_20261206_it_agent.html",
           "dfbfab7764fc444b17f0df56963b29069a687bfcedf45cd3443b3b8bf779d850"),
    "pqi": ("raw/cppg_pqi_2010_0516_20261206_it_agent.html",
            "24797fd820e16e5504618fe9fe241d8fe91b755b3eead362bbf7b4019167ee0f"),
}
NOTICE_URLS = {
    47: "https://cpptest.or.kr/new/board/noticeView.php?b_idx=188",
    48: "https://cpptest.or.kr/new/board/noticeView.php?b_idx=191",
}
AUDIT = ROOT / "audit_cppg_2026_round47_48_it_agent.json"


def text_of(key: str) -> str:
    path, expected = SOURCES[key]
    body = (ROOT / path).read_bytes()
    if hashlib.sha256(body).hexdigest() != expected:
        raise ValueError(f"Official frozen source changed: {path}")
    return BeautifulSoup(body, "html.parser").get_text(" ", strip=True)


def iso(value: str) -> str:
    match = re.fullmatch(r"2026\.(\d{1,2})\.(\d{1,2})", value.strip())
    if not match:
        raise ValueError(f"Unexpected CPPG date: {value}")
    return f"2026-{int(match.group(1)):02d}-{int(match.group(2)):02d}"


def official_rows() -> list[dict]:
    pqi = text_of("pqi")
    if ("자격명 개인정보관리사(CPPG)" not in pqi
            or "자격발급기관 (사)한국씨피오포럼" not in pqi
            or "등록번호 2010-0516" not in pqi
            or not re.search(r"2025\s+등급없음\s+3\s+4,575\s+4,136\s+1,133", pqi)):
        raise ValueError("PQI registration or 2025 acquirer count changed")
    page = BeautifulSoup((ROOT / SOURCES["calendar"][0]).read_bytes(), "html.parser")
    if hashlib.sha256((ROOT / SOURCES["calendar"][0]).read_bytes()).hexdigest() != SOURCES["calendar"][1]:
        raise ValueError("CPPG calendar source changed")
    tables = []
    for table in page.find_all("table"):
        rows = [[cell.get_text(" ", strip=True) for cell in tr.find_all(["th", "td"])]
                for tr in table.find_all("tr")]
        if len(rows) >= 5 and rows[1] == ["시험일자", "2026.4.12", "2026.8.23", "2026.12.6"]:
            tables.append(rows)
    if len(tables) != 1:
        raise ValueError("Expected one CPPG 2026 three-round calendar")
    rows = tables[0]
    if (rows[2][0], rows[3][0], rows[4][0]) != ("원서접수", "시험장소", "합격자 발표"):
        raise ValueError("Unexpected CPPG calendar table headings")
    result = []
    for index, round_number in enumerate((47, 48), start=1):
        match = re.fullmatch(r"(2026\.\d{1,2}\.\d{1,2})\s*~\s*(2026\.\d{1,2}\.\d{1,2})", rows[2][index])
        if not match:
            raise ValueError(f"Unexpected CPPG registration span: {rows[2][index]}")
        reg_start, reg_end = iso(match.group(1)), iso(match.group(2))
        exam, announcement = iso(rows[1][index]), iso(rows[4][index])
        notice = text_of(str(round_number))
        if (f"제{round_number}회 개인정보관리사" not in notice
                or "등록번호 : 제2010-0516호" not in notice
                or f"시험일시 : {exam.replace('-', '.')}" not in notice):
            raise ValueError(f"Issuer notice {round_number} identity or dates changed")
        notice_dates = re.search(r"접수기간\s*:\s*2026\.(\d\d)\.(\d\d).*?~\s*(\d\d)\.(\d\d)", notice)
        if not notice_dates or (
                reg_start != f"2026-{notice_dates.group(1)}-{notice_dates.group(2)}"
                or reg_end != f"2026-{notice_dates.group(3)}-{notice_dates.group(4)}"):
            raise ValueError(f"Issuer notice {round_number} registration span changed")
        result.append({
            "round": round_number,
            "registration_start": reg_start,
            "registration_end": reg_end,
            "exam_date": exam,
            "result_date": announcement,
            "region": rows[3][index],
            "calendar_cells": [rows[i][index] for i in range(1, 5)],
            "notice_url": NOTICE_URLS[round_number],
        })
    return result


def make_event(row: dict) -> dict:
    round_number = row["round"]
    event = empty_event(f"{SOURCE_ID}:{round_number}", SOURCE_ID, round_number,
                        "개인정보관리사(CPPG)", row)
    event.update(
        source_record_id=f"2010-0516:2026:{round_number}",
        source_record_url=row["notice_url"],
        qualification_id=QID,
        qualification_type="등록 민간자격",
        exam_title=f"2026년 제{round_number}회 개인정보관리사(CPPG)",
        exam_kind="정기검정",
        round_label=f"제{round_number}회",
        phase="written",
        phase_raw="필기",
        schedule_year="2026",
        schedule_year_basis="official_issuer_calendar",
        registration_start=row["registration_start"],
        registration_end=row["registration_end"],
        online_registration_raw=row["calendar_cells"][1],
        online_registration_start=row["registration_start"],
        online_registration_end=row["registration_end"],
        exam_date_raw=row["calendar_cells"][0],
        exam_start=row["exam_date"],
        exam_end=row["exam_date"],
        exam_start_time="15:00",
        exam_location=row["region"],
        result_date=row["result_date"],
    )
    return event


def import_rows(connection: sqlite3.Connection, rows: list[dict]) -> None:
    identity = connection.execute(
        "SELECT name,managing_body,status,registration_number,accredited,grade_accredited "
        "FROM qualification WHERE id=?", (QID,),
    ).fetchone()
    if identity != ("개인정보관리사(CPPG)", ISSUER, "등록완료", "2010-0516", "등록", "N"):
        raise ValueError(f"Catalog CPPG identity changed: {identity}")
    if len(rows) != 2 or {row["round"] for row in rows} != {47, 48}:
        raise ValueError("Expected CPPG rounds 47 and 48 only")
    for row in rows:
        duplicate = connection.execute(
            "SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=? "
            "AND source_id<>? LIMIT 1", (QID, row["exam_date"], SOURCE_ID),
        ).fetchone()
        if duplicate:
            raise ValueError(f"CPPG round already saved: {duplicate[0]}")
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "2026년 개인정보관리사(CPPG) 제47·48회 시험일정",
            "provider": ISSUER,
            "source_url": CALENDAR_URL,
            "raw_path": SOURCES["calendar"][0],
            "retrieved_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
            "source_modified_at": None,
            "sha256": SOURCES["calendar"][1],
            "rows": len(rows),
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, [make_event(row) for row in rows])
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("CPPG import violates catalog foreign keys")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    rows = official_rows()
    if args.do_import:
        with sqlite3.connect(args.database, timeout=60) as connection:
            import_rows(connection, rows)
    AUDIT.write_text(json.dumps({
        "checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "imported": args.do_import,
        "qualification_id": QID,
        "registration_number": "2010-0516",
        "pqi_2025_acquirers": 1133,
        "official_calendar_url": CALENDAR_URL,
        "official_notice_urls": NOTICE_URLS,
        "pqi_url": PQI_URL,
        "source_hashes": {name: {"path": path, "sha256": sha}
                          for name, (path, sha) in SOURCES.items()},
        "historical_rounds": rows,
        "future_2027_limit": "Official CPPG calendar and notice list show no 2027 sitting; no date extrapolated.",
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "historical_rounds": len(rows),
                      "future_2027_rounds": 0}, ensure_ascii=False))


if __name__ == "__main__":
    main()
