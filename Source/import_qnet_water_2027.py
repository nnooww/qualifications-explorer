"""Import Q-Net's official 2027 water-facility manager exam plan.

The 2026-11-20 notice No. 2026-187 announces three 1st/2nd-grade rounds.
The 3rd-grade written examination has ended; its single 2027 second-stage
special exam is restricted to eligible previous first-stage passers.

The HTML in raw/ is a table-preserving conversion of the pinned official HWP
(`hwp5html --html`). Both snapshots are checked before any event is written.

    python import_qnet_water_2027.py
    python import_qnet_water_2027.py --apply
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
HWP = ROOT / "raw" / "qnet_water_2027_plan.hwp"
HTML = ROOT / "raw" / "qnet_water_2027_plan.html"
AUDIT = ROOT / "audit_qnet_water_2027.json"
SOURCE_ID = "qnet-2027-water-41-43"
SOURCE_URL = "https://www.q-net.or.kr/crf002.do?gId=54&gSite=L&id=crf00201"
HWP_SHA256 = "1b1f1b0b10915fd66e5b02a75200e388b66293460bf793c9355ff9071bac4899"
HTML_SHA256 = "23bda1bfe4ff1f0061f9060d707f05f6ce5742989c7c84c1aa8e0d47d2695ee4"
DAY = re.compile(r"(?<!\d)(\d{1,2})\.\s*(\d{1,2})\.")
GENERAL_QUALIFICATIONS = (
    ("NP:정수시설운영관리사", "정수시설운영관리사", "1,2급"),
    ("QN:S:9739", "정수시설운영관리사1급", "1급"),
    ("QN:S:9740", "정수시설운영관리사2급", "2급"),
)
SPECIAL_QUALIFICATION = ("QN:S:9741", "정수시설운영관리사3급")


def checked_document() -> BeautifulSoup:
    if hashlib.sha256(HWP.read_bytes()).hexdigest() != HWP_SHA256:
        raise ValueError("The reviewed Q-Net water-facility official HWP changed")
    html = HTML.read_bytes()
    if hashlib.sha256(html).hexdigest() != HTML_SHA256:
        raise ValueError("The reviewed HWP table conversion changed")
    soup = BeautifulSoup(html, "html.parser")
    body = soup.get_text(" ", strip=True)
    if "제41회, 제42회, 제43회 정수시설운영관리사" not in body:
        raise ValueError("The Q-Net 2027 water-facility notice is absent")
    if "3급 검정형 자격시험 폐지" not in body:
        raise ValueError("The 3rd-grade policy note is absent")
    if "제37회 ~ 제40회" not in body or "3급 2차 특별시험" not in body:
        raise ValueError("The special-exam eligibility note is absent")
    return soup


def cells(row) -> list[str]:
    return [cell.get_text(" ", strip=True) for cell in row.find_all(["th", "td"], recursive=False)]


def iso_days(raw: str, expected: int) -> tuple[str, ...]:
    # The official table puts an abbreviated '27.' before the first range day.
    cleaned = re.sub(r"[‘’']\s*27\.", "", raw)
    values = DAY.findall(cleaned)
    if len(values) != expected:
        raise ValueError(f"Unexpected Q-Net date cells: {raw!r}")
    return tuple(date(2027, int(month), int(day)).isoformat() for month, day in values)


def parse_general_row(values: list[str]) -> dict:
    if len(values) != 7 or values[0] not in {"제41회", "제42회", "제43회"}:
        raise ValueError(f"Unexpected water-facility round: {values!r}")
    registration = iso_days(values[1], 2)
    extra_registration = iso_days(values[2], 2)
    exam = iso_days(values[3], 1)[0]
    preliminary_result = iso_days(values[4], 1)[0]
    document_submission = iso_days(values[5], 2)
    result = iso_days(values[6], 1)[0]
    if not (registration[0] <= registration[1] < extra_registration[0]
            <= extra_registration[1] < exam < preliminary_result
            <= document_submission[0] <= document_submission[1] < result):
        raise ValueError(f"Unexpected Q-Net round date order: {values!r}")
    return {
        "round": values[0], "registration_start": registration[0],
        "registration_end": registration[1],
        "extra_registration_start": extra_registration[0],
        "extra_registration_end": extra_registration[1],
        "exam_date": exam, "preliminary_result_date": preliminary_result,
        "document_submission_start": document_submission[0],
        "document_submission_end": document_submission[1],
        "result_date": result, "raw_cells": values,
    }


def official_rows() -> tuple[list[dict], dict]:
    tables = checked_document().find_all("table")
    # These are the two schedule tables in the pinned HWP conversion.
    if len(tables) != 54:
        raise ValueError("The official HWP table layout changed")
    special_grid = [cells(row) for row in tables[7].find_all("tr")]
    general_grid = [cells(row) for row in tables[8].find_all("tr")]
    if len(special_grid) != 3 or special_grid[2][0] != "제42회":
        raise ValueError("The single 3rd-grade special-exam schedule is missing")
    if len(general_grid) != 5 or "시험시행일" not in general_grid[0][2]:
        raise ValueError("The three general water-facility rounds are missing")
    general = [parse_general_row(row) for row in general_grid[2:]]
    if [row["round"] for row in general] != ["제41회", "제42회", "제43회"]:
        raise ValueError("Unexpected water-facility round ordering")
    special_cells = special_grid[2]
    if len(special_cells) != 6 or special_cells[3] != "서울, 부산, 광주, 대전":
        raise ValueError("Unexpected special-exam schedule structure")
    special = {
        "round": special_cells[0],
        "registration_start": iso_days(special_cells[1], 2)[0],
        "registration_end": iso_days(special_cells[1], 2)[1],
        "extra_registration_start": iso_days(special_cells[2], 2)[0],
        "extra_registration_end": iso_days(special_cells[2], 2)[1],
        "exam_date": iso_days(special_cells[4], 1)[0],
        "result_date": iso_days(special_cells[5], 1)[0],
        "location": special_cells[3],
        "eligibility": "제37회부터 제40회까지 정수시설운영관리사 3급 1차 시험 합격자만 응시 가능",
        "raw_cells": special_cells,
    }
    round_42 = general[1]
    for field in ("registration_start", "registration_end", "extra_registration_start",
                  "extra_registration_end", "exam_date", "result_date"):
        if special[field] != round_42[field]:
            raise ValueError(f"Special exam differs from official round 42: {field}")
    return general, special


def checked_qualification(connection: sqlite3.Connection, identifier: str, name: str) -> None:
    matches = connection.execute(
        "SELECT id FROM qualification WHERE id=? AND name=? "
        "AND family='national_professional' AND COALESCE(status,'') <> '미운영'",
        (identifier, name),
    ).fetchall()
    if matches != [(identifier,)]:
        raise ValueError(f"Current water-facility catalog mapping missing: {identifier}")


def build_events(general: list[dict], special: dict,
                 connection: sqlite3.Connection) -> list[dict]:
    for identifier, name, _ in GENERAL_QUALIFICATIONS:
        checked_qualification(connection, identifier, name)
    events = []
    for row in general:
        for identifier, name, grade in GENERAL_QUALIFICATIONS:
            for phase, phase_label in (("written", "1차"), ("practical", "2차")):
                index = len(events) + 1
                event = empty_event(f"{SOURCE_ID}:{index}", SOURCE_ID, index, name,
                                    {"notice_row": row, "grade": grade, "phase": phase_label})
                event.update(
                    source_record_id=f"2026-187:{row['round']}:{grade}:{phase_label}",
                    source_record_url=SOURCE_URL,
                    qualification_id=identifier,
                    qualification_type="국가전문자격",
                    exam_title=f"2027년도 {row['round']} 정수시설운영관리사 {grade} {phase_label} 시험",
                    exam_kind="국가시험",
                    round_label=row["round"],
                    phase=phase,
                    phase_raw=phase_label,
                    schedule_year="2027",
                    schedule_year_basis="official_exam_date",
                    registration_start=row["registration_start"],
                    registration_end=row["registration_end"],
                    online_registration_raw=row["raw_cells"][1],
                    online_registration_start=row["registration_start"],
                    online_registration_end=row["registration_end"],
                    exam_date_raw=row["raw_cells"][3],
                    exam_start=row["exam_date"],
                    exam_end=row["exam_date"],
                    result_date=(row["preliminary_result_date"] if phase == "written"
                                 else row["result_date"]),
                )
                events.append(event)
    # The announced 3rd-grade exam is solely for past first-stage passers. A
    # new applicant cannot take the examination route, so no public next-exam
    # event is created for QN:S:9741. Its dates remain in the audit below.
    if len(events) != 18:
        raise ValueError("The reviewed water-facility plan must yield 18 public events")
    return events


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    general, special = official_rows()
    connection = sqlite3.connect(DB)
    try:
        connection.execute("PRAGMA foreign_keys=ON")
        events = build_events(general, special, connection)
        captured_at = datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds")
        report = {
            "source_id": SOURCE_ID, "source_url": SOURCE_URL,
            "retrieved_at_kst": captured_at,
            "source_modified_at": "2026-11-20",
            "hwp_sha256": HWP_SHA256, "html_sha256": HTML_SHA256,
            "general_rounds": general, "restricted_special_round": special,
            "third_grade_exam_route": "검정형 폐지, 양성과정 이수형만 운영",
            "third_grade_search_visibility": "미운영",
            "qualification_ids": sorted({event["qualification_id"] for event in events}),
            "events": len(events), "applied": args.apply,
        }
        if args.apply:
            with connection:
                upsert_source(connection, {
                    "id": SOURCE_ID,
                    "title": "Q-Net 2027년도 제41, 42, 43회 정수시설운영관리사 자격시험 시행계획",
                    "provider": "한국산업인력공단",
                    "source_url": SOURCE_URL,
                    "raw_path": str(HWP.relative_to(ROOT)).replace("\\", "/"),
                    "retrieved_at_kst": captured_at,
                    "source_modified_at": "2026-11-20",
                    "sha256": HWP_SHA256,
                    "rows": 4,
                })
                connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
                connection.executemany(INSERT_EVENT, events)
                third_id, third_name = SPECIAL_QUALIFICATION
                matches = connection.execute(
                    "SELECT id FROM qualification WHERE id=? AND name=? AND family='national_professional'",
                    (third_id, third_name),
                ).fetchall()
                if matches != [(third_id,)]:
                    raise ValueError("Q-Net 3rd-grade exam catalog mapping changed")
                connection.execute("UPDATE qualification SET status='미운영' WHERE id=?", (third_id,))
        AUDIT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"qualifications": len(report["qualification_ids"]),
                          "general_rounds": len(general), "special_rounds": 1,
                          "events": len(events), "applied": args.apply}, ensure_ascii=False))
    finally:
        connection.close()


if __name__ == "__main__":
    main()
