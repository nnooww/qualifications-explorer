"""Backfill verified ICQA 2026 PC-maintenance stages missing from the catalog.

The current ICQA schedule lists twelve grade/stage rows. Two late practical
stages were saved from their own official notices already, so only the other
ten are imported. Run without --import to validate the frozen official page.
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
RAW = ROOT / "raw/icqa_pc_2026_20261206_it_agent.html"
PQI_RAW = ROOT / "raw/icqa_pc_1_pqi_20261206.html"
AUDIT = ROOT / "audit_icqa_pc_2026_history_it_agent.json"
SHA256 = "5955247f847bd424e4f2abfe5d6d65be225b41fa78d045db732848f31de0233a"
PQI_SHA256 = "89aa84bde3c16e10340d7cc9d1cb8a9a8aba77a3679a56c4ff3dece4301a619e"
URL = "https://exam.icqa.or.kr/cn/page/pc"
PQI_URL = "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=352"
SOURCE_ID = "icqa-pc-2026-history-it-agent"
QID = "P:2008-0213"
IDENTITY = (
    "PC정비사", "(사)한국정보통신자격협회", "등록완료",
    "2008-0213", "공인", "Y",
)
HEADERS = ["회수", "등급", "과목", "접수기간", "수검일자", "합격발표", "검정예정지역"]
EXISTING = {("1급", "실기", "2026-11-29"), ("2급", "실기", "2026-12-06")}


def official_rows() -> list[dict]:
    pqi_body = PQI_RAW.read_bytes()
    if hashlib.sha256(pqi_body).hexdigest() != PQI_SHA256:
        raise ValueError("Frozen PQI acquisition source changed")
    pqi_text = BeautifulSoup(pqi_body, "html.parser").get_text(" ", strip=True)
    if ("등록번호 2008-0213" not in pqi_text
            or "자격명 PC정비사" not in pqi_text
            or not re.search(r"2021\s+2급\(공인\)\s+4\s+9,682\s+8,240\s+2,928", pqi_text)):
        raise ValueError("PQI identity or grade-two 2021 acquirers changed")
    body = RAW.read_bytes()
    if hashlib.sha256(body).hexdigest() != SHA256:
        raise ValueError("Frozen ICQA page changed")
    soup = BeautifulSoup(body, "html.parser")
    text = soup.get_text(" ", strip=True)
    if "등록번호 : 2008-0213" not in text or "한국정보통신자격협회" not in text:
        raise ValueError("ICQA page does not prove the exact qualification")
    found = []
    for table in soup.find_all("table"):
        rows = [[cell.get_text(" ", strip=True) for cell in tr.find_all(["th", "td"])]
                for tr in table.find_all("tr")]
        if rows and rows[0] == HEADERS and len(rows) == 13:
            found.append(rows[1:])
    if len(found) != 1:
        raise ValueError("Expected one twelve-stage ICQA PC-maintenance schedule")
    result = []
    for cells in found[0]:
        if len(cells) != 7 or not re.fullmatch(r"2026년 제0[1-4]회", cells[0]):
            raise ValueError(f"Unexpected ICQA row: {cells}")
        round_label, grade, phase, registration, exam, announcement, region = cells
        if grade not in {"1급", "2급"} or phase not in {"필기", "실기"}:
            raise ValueError(f"Unexpected ICQA grade/stage: {cells}")
        dates = re.fullmatch(r"(2026-\d\d-\d\d)~\s*(2026-\d\d-\d\d)", registration)
        if not dates or not re.fullmatch(r"2026-\d\d-\d\d", exam) or not re.fullmatch(
                r"2026-\d\d-\d\d", announcement):
            raise ValueError(f"Unexpected ICQA date format: {cells}")
        result.append({
            "round_label": round_label, "grade": grade, "phase_raw": phase,
            "registration_start": dates.group(1), "registration_end": dates.group(2),
            "exam_date": exam, "result_date": announcement, "region": region,
            "official_cells": cells,
        })
    if {tuple(row[k] for k in ("grade", "phase_raw", "exam_date")) for row in result
            if tuple(row[k] for k in ("grade", "phase_raw", "exam_date")) in EXISTING} != EXISTING:
        raise ValueError("ICQA's two already-saved rows changed")
    if any(row["grade"] == "1급" for row in result[4:]):
        raise ValueError("Unexpected ICQA grade ordering")
    if len([r for r in result if r["grade"] == "1급"]) != 4:
        raise ValueError("Expected four grade-one stages")
    return result


def missing_rows(rows: list[dict]) -> list[dict]:
    return [row for row in rows
            if (row["grade"], row["phase_raw"], row["exam_date"]) not in EXISTING]


def make_event(row: dict) -> dict:
    round_number = int(re.search(r"제(\d+)회", row["round_label"]).group(1))
    phase = "written" if row["phase_raw"] == "필기" else "practical"
    key = f"{row['grade']}:{round_number}:{phase}"
    event = empty_event(f"{SOURCE_ID}:{key}", SOURCE_ID, round_number,
                        "PC정비사", row)
    event.update(
        source_record_id=f"2008-0213:2026:{key}",
        source_record_url=URL,
        qualification_id=QID,
        qualification_type="등록 민간자격",
        exam_title=f"2026년 제{round_number}회 PC정비사 {row['grade']} {row['phase_raw']}",
        exam_kind="정기검정",
        round_label=f"제{round_number}회 {row['grade']}",
        phase=phase,
        phase_raw=row["phase_raw"],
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
    if identity != IDENTITY:
        raise ValueError(f"Catalog qualification identity changed: {identity}")
    if len(rows) != 10:
        raise ValueError(f"Expected ten missing stages, got {len(rows)}")
    existing = connection.execute(
        "SELECT exam_start,phase,exam_title FROM exam_event "
        "WHERE qualification_id=? AND source_id IN "
        "('icqa-2026-nov29-results','icqa-2026-december')", (QID,),
    ).fetchall()
    if len(existing) != 2 or {r[0] for r in existing} != {"2026-11-29", "2026-12-06"}:
        raise ValueError("Two separately sourced late ICQA stages changed")
    for row in rows:
        if connection.execute(
            "SELECT 1 FROM exam_event WHERE qualification_id=? AND exam_start=? AND "
            "source_id<>? LIMIT 1", (QID, row["exam_date"], SOURCE_ID),
        ).fetchone():
            raise ValueError(f"ICQA stage already saved elsewhere: {row['exam_date']}")
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "2026년 PC정비사 1급 및 2급 필기·실기 시험일정",
            "provider": "(사)한국정보통신자격협회",
            "source_url": URL,
            "raw_path": RAW.relative_to(ROOT).as_posix(),
            "retrieved_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
            "source_modified_at": None,
            "sha256": SHA256,
            "rows": len(rows),
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, [make_event(row) for row in rows])
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("ICQA import violates foreign keys")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    rows = official_rows()
    selected = missing_rows(rows)
    if args.do_import:
        with sqlite3.connect(args.database, timeout=60) as connection:
            import_rows(connection, selected)
    audit = {
        "checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "imported": args.do_import,
        "source_url": URL,
        "pqi_acquisition_url": PQI_URL,
        "pqi_raw_path": PQI_RAW.relative_to(ROOT).as_posix(),
        "pqi_sha256": PQI_SHA256,
        "pqi_2021_grade2_acquirers": 2928,
        "raw_path": RAW.relative_to(ROOT).as_posix(),
        "sha256": SHA256,
        "qualification_id": QID,
        "registration_number": "2008-0213",
        "official_stage_count": len(rows),
        "separately_saved_stages": sorted(EXISTING),
        "imported_stage_count": len(selected),
        "imported_stages": [{key: row[key] for key in (
            "round_label", "grade", "phase_raw", "registration_start",
            "registration_end", "exam_date", "result_date", "region")}
            for row in selected],
        "future_2027_limit": "The checked official table lists 2026 rows only. No 2027 date is inferred.",
    }
    AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "historical_stages": len(selected),
                      "future_2027_stages": 0}, ensure_ascii=False))


if __name__ == "__main__":
    main()
