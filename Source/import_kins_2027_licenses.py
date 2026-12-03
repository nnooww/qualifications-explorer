"""Import KINS's official 2027 nuclear licence exam schedule.

The source is the 2026-10-30 KINS notice No. 19. The cached official HTML is
parsed on each run; a hash and exact table shape prevent silent date drift.

    python import_kins_2027_licenses.py
    python import_kins_2027_licenses.py --apply
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
HTML = ROOT / "raw" / "kins_2027_license_schedule.html"
AUDIT = ROOT / "audit_kins_2027_licenses.json"
SOURCE_ID = "kins-2027-license-exam-plan"
SOURCE_URL = "https://license.kins.re.kr/lice/LiceAction?act=KLIAC110R"
PROVIDER = "한국원자력안전기술원"
HTML_SHA256 = "aa09d3c43e576361ed16926036f4cebfa34e9ba325085d7398c721733d2948b1"
HEADERS = [
    "횟수", "시험구분", "필기시험 원서접수(인터넷)", "필기 시험",
    "필기시험 합격자 발표", "실기시험 원서접수(인터넷)",
    "실기 시험", "합격자 발표",
]
PERIOD = re.compile(r"^(\d{1,2})\.(\d{1,2})(?:~(?:(\d{1,2})\.)?(\d{1,2}))?$")
EXPECTED_NAMES = {
    "원자로조종사면허", "원자로조종감독자면허",
    "핵연료물질취급감독자면허", "핵연료물질취급자면허",
    "방사성동위원소취급자일반면허", "방사성동위원소취급자특수면허",
    "방사선취급감독자면허",
}


def parse_period(value: str) -> tuple[str, str]:
    match = PERIOD.fullmatch(value.strip())
    if not match:
        raise ValueError(f"Unexpected official date: {value!r}")
    month, day, end_month, end_day = match.groups()
    start = date(2027, int(month), int(day)).isoformat()
    end = date(2027, int(end_month or month), int(end_day or day)).isoformat()
    if end < start:
        raise ValueError(f"Official period ends before it starts: {value!r}")
    return start, end


def official_rows() -> list[dict]:
    content = HTML.read_bytes()
    digest = hashlib.sha256(content).hexdigest()
    if digest != HTML_SHA256:
        raise ValueError("The KINS official HTML differs from the reviewed snapshot")
    soup = BeautifulSoup(content, "html.parser")
    body = soup.get_text(" ", strip=True)
    if "2027년도 원자력관계면허시험 시행공고" not in body:
        raise ValueError("KINS 2027 licence notice is missing")
    if "2026년 10월 30일" not in body:
        raise ValueError("KINS notice date changed")
    tables = soup.select("table")
    if not tables:
        raise ValueError("KINS schedule table is missing")
    grid = [
        [cell.get_text(" ", strip=True) for cell in row.find_all(["th", "td"], recursive=False)]
        for row in tables[0].select("tr")
    ]
    if grid[0] != HEADERS or len(grid) != 10 or any(len(row) != 8 for row in grid):
        raise ValueError("The KINS schedule table structure changed")
    result = []
    for index, values in enumerate(grid[1:], start=1):
        round_label, title, written_registration, written_exam, written_result, \
            practical_registration, practical_exam, practical_result = values
        if round_label not in {"2027-1", "2027-2"} or "면허시험" not in title:
            raise ValueError(f"Unrecognized KINS schedule row: {values!r}")
        name = title.split("면허시험", 1)[0] + "면허"
        if name not in EXPECTED_NAMES:
            raise ValueError(f"KINS exam has no reviewed catalog mapping: {title!r}")
        written_start, written_end = parse_period(written_exam)
        registration_start, registration_end = parse_period(written_registration)
        result_start, result_end = parse_period(written_result)
        if registration_end >= written_start or result_start < written_end:
            raise ValueError(f"KINS written date order differs: {title!r}")
        phases = [{
            "phase": "written", "phase_raw": "필기",
            "registration_raw": written_registration,
            "registration_start": registration_start,
            "registration_end": registration_end,
            "exam_raw": written_exam,
            "exam_start": written_start,
            "exam_end": written_end,
            "result_raw": written_result,
            "result_start": result_start,
            "result_end": result_end,
        }]
        practical_values = (practical_registration, practical_exam, practical_result)
        if practical_values != ("-", "-", "-"):
            if "-" in practical_values:
                raise ValueError(f"Incomplete KINS practical dates: {title!r}")
            registration_start, registration_end = parse_period(practical_registration)
            practical_start, practical_end = parse_period(practical_exam)
            result_start, result_end = parse_period(practical_result)
            if registration_end >= practical_start or result_start < practical_end:
                raise ValueError(f"KINS practical date order differs: {title!r}")
            phases.append({
                "phase": "practical", "phase_raw": "실기",
                "registration_raw": practical_registration,
                "registration_start": registration_start,
                "registration_end": registration_end,
                "exam_raw": practical_exam,
                "exam_start": practical_start,
                "exam_end": practical_end,
                "result_raw": practical_result,
                "result_start": result_start,
                "result_end": result_end,
            })
        result.append({"source_row": index, "name": name, "title": title,
                       "round": round_label, "raw_cells": values, "phases": phases})
    if {row["name"] for row in result} != EXPECTED_NAMES:
        raise ValueError("Some KINS licence qualifications are absent")
    return result


def build_events(rows: list[dict], connection: sqlite3.Connection) -> list[dict]:
    events = []
    for row in rows:
        identifier = f"NP:{row['name']}"
        match = connection.execute(
            "SELECT id FROM qualification WHERE id=? AND name=? "
            "AND family='national_professional' AND managing_body=? "
            "AND COALESCE(status,'') <> '미운영'",
            (identifier, row["name"], PROVIDER),
        ).fetchall()
        if match != [(identifier,)]:
            raise ValueError(f"No unique current KINS qualification: {row['name']}")
        for phase in row["phases"]:
            index = len(events) + 1
            event = empty_event(f"{SOURCE_ID}:{index}", SOURCE_ID, index,
                                row["name"], {"notice_row": row, "phase": phase})
            event.update(
                source_record_id=f"{row['round']}:{row['name']}:{phase['phase']}",
                source_record_url=SOURCE_URL,
                qualification_id=identifier,
                qualification_type="국가전문자격",
                exam_title=f"2027년 {row['title']} {phase['phase_raw']}",
                exam_kind="면허시험",
                round_label=row["round"],
                phase=phase["phase"],
                phase_raw=phase["phase_raw"],
                schedule_year="2027",
                schedule_year_basis="official_exam_date",
                registration_start=phase["registration_start"],
                registration_end=phase["registration_end"],
                online_registration_raw=phase["registration_raw"],
                online_registration_start=phase["registration_start"],
                online_registration_end=phase["registration_end"],
                exam_date_raw=phase["exam_raw"],
                exam_start=phase["exam_start"],
                exam_end=phase["exam_end"],
                result_date=phase["result_start"],
                result_date_end=phase["result_end"],
            )
            events.append(event)
    if len(events) != 13:
        raise ValueError("The 2027 KINS schedule must yield thirteen exam phases")
    return events


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    rows = official_rows()
    connection = sqlite3.connect(DB)
    try:
        connection.execute("PRAGMA foreign_keys=ON")
        events = build_events(rows, connection)
        captured_at = datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds")
        report = {
            "source_url": SOURCE_URL, "source_id": SOURCE_ID,
            "source_modified_at": "2026-10-30", "retrieved_at_kst": captured_at,
            "html_sha256": HTML_SHA256, "qualifications": len(EXPECTED_NAMES),
            "events": len(events), "rows": rows, "applied": args.apply,
        }
        if args.apply:
            with connection:
                upsert_source(connection, {
                    "id": SOURCE_ID,
                    "title": "한국원자력안전기술원 2027년도 원자력관계면허시험 시행공고",
                    "provider": PROVIDER,
                    "source_url": SOURCE_URL,
                    "raw_path": str(HTML.relative_to(ROOT)).replace("\\", "/"),
                    "retrieved_at_kst": captured_at,
                    "source_modified_at": "2026-10-30",
                    "sha256": HTML_SHA256,
                    "rows": len(rows),
                })
                connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
                connection.executemany(INSERT_EVENT, events)
        AUDIT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                         encoding="utf-8")
        print(json.dumps({"qualifications": len(EXPECTED_NAMES),
                          "events": len(events), "applied": args.apply},
                         ensure_ascii=False))
    finally:
        connection.close()


if __name__ == "__main__":
    main()
