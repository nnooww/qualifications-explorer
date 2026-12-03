"""Import the FSC's published 2027 certified public accountant exam plan."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import fitz

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
PDF = ROOT / "raw" / "fsc_cpa_2027_notice_20261127.pdf"
AUDIT = ROOT / "audit_fsc_cpa_2027_20261201.json"
SOURCE_ID = "fsc-cpa-2027"
SOURCE_URL = "https://www.fsc.go.kr/po040200/88258"
PDF_URL = "https://www.fsc.go.kr/comm/getFile?fileNo=2&fileTy=ATTACH&srvcId=BBSTY1&upperNo=88258"
EXPECTED_SHA256 = "fdd7467c7b786efebe829812013f9a18a8e2fb4478463a472a9d3b232b6ad82b"
QUALIFICATION_ID = "NP:공인회계사"


def compact(value: str) -> str:
    return re.sub(r"\s+", "", value)


def official_rows() -> list[dict]:
    raw = PDF.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED_SHA256:
        raise ValueError("FSC official PDF changed; review before importing")
    with fitz.open(stream=raw, filetype="pdf") as document:
        if len(document) != 11:
            raise ValueError("Unexpected FSC notice page count")
        identity = compact(document[0].get_text())
        plan = compact(document[1].get_text())
        methods = compact(document[2].get_text())
        registration = compact(document[5].get_text())
    if "금융위원회공고제2026-767호" not in identity or "2027년도제62회공인회계사시험시행계획공고" not in identity:
        raise ValueError("Unexpected FSC notice identity")
    expected_plan = (
        "제1차시험2월5일(금)2월28일(일)4월9일(금)서울,부산,대구,광주,대전",
        "제2차시험6월4일(금)6월26일(토)∼6월27일(일)9월3일(금)서울",
    )
    expected_registration = (
        "제1차시험2027년1월7일(목)09:00～1월19일(화)18:00",
        "제2차시험2027년5월6일(목)09:00～5월18일(화)18:00",
    )
    if not all(value in plan for value in expected_plan):
        raise ValueError("FSC exam, result or city table changed")
    if not all(value in registration for value in expected_registration):
        raise ValueError("FSC registration period table changed")
    if "제1차시험:객관식필기시험" not in methods or "제2차시험:주관식필기시험" not in methods:
        raise ValueError("FSC exam methods changed")
    rows = [
        {
            "stage": "제1차시험", "method": "객관식 필기시험",
            "registration_start": "2027-01-07", "registration_end": "2027-01-19",
            "registration_raw": "2027년 1월 7일(목) 09:00 ~ 1월 19일(화) 18:00",
            "exam_start": "2027-02-28", "exam_end": "2027-02-28",
            "exam_date_raw": "2027년 2월 28일(일)",
            "result_date": "2027-04-09", "place_time_notice_on": "2027-02-05",
            "exam_region": "서울, 부산, 대구, 광주, 대전",
        },
        {
            "stage": "제2차시험", "method": "주관식 필기시험",
            "registration_start": "2027-05-06", "registration_end": "2027-05-18",
            "registration_raw": "2027년 5월 6일(목) 09:00 ~ 5월 18일(화) 18:00",
            "exam_start": "2027-06-26", "exam_end": "2027-06-27",
            "exam_date_raw": "2027년 6월 26일(토) ~ 6월 27일(일)",
            "result_date": "2027-09-03", "place_time_notice_on": "2027-06-04",
            "exam_region": "서울",
        },
    ]
    for row in rows:
        if not (row["registration_start"] <= row["registration_end"] < row["exam_start"]
                <= row["exam_end"] < row["result_date"]):
            raise ValueError(f"Invalid FSC date sequence: {row}")
    return rows


def build_events(rows: list[dict]) -> list[dict]:
    events = []
    for number, row in enumerate(rows, start=1):
        event = empty_event(f"{SOURCE_ID}:{number}", SOURCE_ID, number,
                            "공인회계사", row)
        event.update(
            source_record_id=f"2026-767:{number}", source_record_url=PDF_URL,
            qualification_id=QUALIFICATION_ID,
            qualification_type="국가전문자격",
            exam_title=f"2027년도 제62회 공인회계사 {row['stage']}",
            exam_kind="국가시험", round_label="제62회",
            phase="written", phase_raw=f"{row['stage']} {row['method']}",
            schedule_year="2027", schedule_year_basis="official_issuer_notice",
            registration_start=row["registration_start"],
            registration_end=row["registration_end"],
            online_registration_raw=row["registration_raw"],
            online_registration_start=row["registration_start"],
            online_registration_end=row["registration_end"],
            exam_date_raw=row["exam_date_raw"],
            exam_start=row["exam_start"], exam_end=row["exam_end"],
            exam_location=row["exam_region"], result_date=row["result_date"],
        )
        events.append(event)
    return events


def import_events(connection: sqlite3.Connection, events: list[dict]) -> None:
    connection.execute("PRAGMA foreign_keys=ON")
    identity = connection.execute(
        "SELECT id,name,family,status FROM qualification WHERE id=?",
        (QUALIFICATION_ID,),
    ).fetchone()
    if not identity or identity[:3] != (QUALIFICATION_ID, "공인회계사", "national_professional") or identity[3] == "미운영":
        raise ValueError(f"Catalog identity changed: {identity}")
    duplicates = connection.execute(
        "SELECT id,exam_start FROM exam_event WHERE qualification_id=? "
        "AND source_id<>? AND exam_start IN (?, ?)",
        (QUALIFICATION_ID, SOURCE_ID, events[0]["exam_start"], events[1]["exam_start"]),
    ).fetchall()
    if duplicates:
        raise ValueError(f"Another source already supplied an FSC exam date: {duplicates}")
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "2027년도 제62회 공인회계사시험 시행계획 공고",
            "provider": "금융위원회", "source_url": SOURCE_URL,
            "raw_path": str(PDF.relative_to(ROOT)).replace("\\", "/"),
            "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
            "source_modified_at": "2026-11-27", "sha256": EXPECTED_SHA256,
            "rows": len(events),
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        for event in events:
            connection.execute(INSERT_EVENT, event)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    rows = official_rows()
    events = build_events(rows)
    if args.do_import:
        with sqlite3.connect(args.database, timeout=30) as connection:
            import_events(connection, events)
    args.audit_output.write_text(json.dumps({
        "source_url": SOURCE_URL, "pdf_url": PDF_URL,
        "source_sha256": EXPECTED_SHA256, "source_modified_at": "2026-11-27",
        "qualification_id": QUALIFICATION_ID, "events": len(events), "rows": rows,
        "applied": args.do_import,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
