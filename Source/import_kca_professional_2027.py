"""Import KCA's published 2027 wireless-operator examination dates.

The six non-aviation subjects share nine written-exam rounds. Aviation radio
has a separate nine-round table with written and practical stages. Tentative
reserve days in that table are retained in the source payload, not presented
as confirmed additional exam days.

    python import_kca_professional_2027.py
    python import_kca_professional_2027.py --apply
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
HTML = ROOT / "raw" / "kca_2027_annual_national.html"
AUDIT = ROOT / "audit_kca_professional_2027.json"
SOURCE_ID = "kca-2027-professional-wireless"
SOURCE_URL = "https://www.cq.or.kr/qh_quagm03_001.do"
PROVIDER = "한국방송통신전파진흥원"
HTML_SHA256 = "f16680e16379904d289ea74aa946d3baf4c9d6ba72d7e76e0640536e99d209ee"
YEAR = 2027

NON_AVIATION_SUBJECTS = (
    ("육상무선통신사", "NP:무선통신사"),
    ("해상무선통신사", "NP:무선통신사"),
    ("제1급아마추어무선기사", "NP:아마추어무선기사"),
    ("제2급아마추어무선기사", "NP:아마추어무선기사"),
    ("제3급아마추어무선기사(전신)", "NP:아마추어무선기사"),
    ("제3급아마추어무선기사(전화)", "NP:아마추어무선기사"),
)
AVIATION_SUBJECT = "항공무선통신사"
DATE_TOKEN = re.compile(r"(\d{1,2})\.(\d{1,2})\(([월화수목금토일])\)")


def cells(row) -> list[str]:
    return [c.get_text(" ", strip=True) for c in row.find_all(["th", "td"], recursive=False)]


def parse_day(raw: str) -> str:
    matches = list(DATE_TOKEN.finditer(raw))
    if len(matches) != 1 or matches[0].start() != 0 or matches[0].end() != len(raw):
        raise ValueError(f"Expected one KCA day, got {raw!r}")
    return date(YEAR, int(matches[0][1]), int(matches[0][2])).isoformat()


def parse_period(raw: str) -> tuple[str, str]:
    parts = raw.split("~")
    if len(parts) != 2:
        raise ValueError(f"Expected one KCA date interval, got {raw!r}")
    start, end = [parse_day(part.strip()) for part in parts]
    if end < start:
        raise ValueError(f"KCA interval is reversed: {raw!r}")
    return start, end


def parse_aviation_day(raw: str) -> tuple[str, str | None]:
    parts = raw.split(", (예비)")
    if len(parts) not in {1, 2}:
        raise ValueError(f"Unexpected KCA aviation date: {raw!r}")
    main = parse_day(parts[0].strip())
    reserve = parse_day(parts[1].strip()) if len(parts) == 2 else None
    if reserve and reserve <= main:
        raise ValueError(f"Reserve date must follow the primary date: {raw!r}")
    return main, reserve


def official_rows() -> tuple[list[dict], list[dict]]:
    content = HTML.read_bytes()
    if hashlib.sha256(content).hexdigest() != HTML_SHA256:
        raise ValueError("KCA official HTML differs from the reviewed snapshot")
    soup = BeautifulSoup(content, "html.parser")
    if "2027년도 국가기술자격검정" not in soup.get_text(" ", strip=True):
        raise ValueError("KCA official schedule year changed")
    tables = soup.find_all("table")
    if len(tables) < 6:
        raise ValueError("KCA professional exam tables are missing")
    common_grid = [cells(row) for row in tables[4].select("tr")]
    aviation_grid = [cells(row) for row in tables[5].select("tr")]
    if (common_grid[0] != ["6종목(항공제외) 세부 시행일정"] or
            common_grid[1] != ["회차", "접수일자", "시험일자", "합격자발표"] or
            len(common_grid) != 11 or any(len(row) != 4 for row in common_grid[2:])):
        raise ValueError("KCA six-subject table structure changed")
    if (aviation_grid[0] != ["항공무선통신사 세부 시행일정"] or
            aviation_grid[1] != ["회차", "접수일자", "시험일자", "합격발표"] or
            len(aviation_grid) != 20):
        raise ValueError("KCA aviation table structure changed")
    common_rows = []
    for table_row, row in enumerate(common_grid[2:], start=2):
        round_number, registration_raw, exam_raw, result_raw = row
        if int(round_number) != table_row - 1:
            raise ValueError(f"KCA six-subject round changed: {row!r}")
        registration_start, registration_end = parse_period(registration_raw)
        exam_day, result_day = parse_day(exam_raw), parse_day(result_raw)
        if registration_end >= exam_day or result_day < exam_day:
            raise ValueError(f"KCA six-subject date order changed: {row!r}")
        common_rows.append({
            "table": 4, "table_row": table_row, "round": int(round_number),
            "raw_cells": row, "registration_start": registration_start,
            "registration_end": registration_end, "registration_raw": registration_raw,
            "exam_start": exam_day, "exam_raw": exam_raw, "result_date": result_day,
        })
    aviation_rows = []
    for round_number in range(1, 10):
        written_index = round_number * 2
        practical_index = written_index + 1
        written = aviation_grid[written_index]
        practical = aviation_grid[practical_index]
        if (len(written) != 5 or len(practical) != 4 or
                written[:2] != [str(round_number), "필기"] or practical[0] != "실기"):
            raise ValueError(f"KCA aviation round {round_number} changed")
        registration_start, registration_end = parse_period(written[2])
        written_day, reserve_day = parse_aviation_day(written[3])
        written_result, written_result_reserve = parse_aviation_day(written[4])
        practical_registration, practical_registration_reserve = parse_aviation_day(practical[1])
        practical_day, practical_reserve = parse_aviation_day(practical[2])
        practical_result = parse_day(practical[3])
        if not (registration_end < written_day == written_result == practical_registration == practical_day < practical_result):
            raise ValueError(f"KCA aviation date order changed in round {round_number}")
        if len({reserve_day, written_result_reserve, practical_registration_reserve, practical_reserve}) != 1:
            raise ValueError(f"KCA aviation reserve days disagree in round {round_number}")
        aviation_rows.extend([
            {
                "table": 5, "table_row": written_index, "round": round_number,
                "phase": "written", "phase_raw": "필기", "raw_cells": written,
                "registration_start": registration_start, "registration_end": registration_end,
                "registration_raw": written[2], "exam_start": written_day,
                "exam_raw": written[3], "reserve_day": reserve_day,
                "result_date": written_result,
            },
            {
                "table": 5, "table_row": practical_index, "round": round_number,
                "phase": "practical", "phase_raw": "실기", "raw_cells": practical,
                "registration_start": practical_registration,
                "registration_end": practical_registration,
                "registration_raw": practical[1], "exam_start": practical_day,
                "exam_raw": practical[2], "reserve_day": practical_reserve,
                "result_date": practical_result,
            },
        ])
    return common_rows, aviation_rows


def build_events(common_rows: list[dict], aviation_rows: list[dict], connection: sqlite3.Connection) -> list[dict]:
    for identifier, name in (("NP:무선통신사", "무선통신사"),
                             ("NP:아마추어무선기사", "아마추어무선기사")):
        row = connection.execute(
            "SELECT id FROM qualification WHERE id=? AND name=? AND family='national_professional' "
            "AND managing_body=? AND COALESCE(status,'') <> '미운영'",
            (identifier, name, PROVIDER),
        ).fetchall()
        if row != [(identifier,)]:
            raise ValueError(f"Current KCA umbrella qualification missing: {identifier}")
    output = []

    def append(subject: str, identifier: str, row: dict) -> None:
        line = len(output) + 1
        phase = row.get("phase", "written")
        phase_raw = row.get("phase_raw", "필기")
        payload = {"subject": subject, "official_table": row["table"],
                   "official_table_row": row["table_row"], "row": row,
                   "reserve_day_is_tentative": bool(row.get("reserve_day"))}
        event = empty_event(f"{SOURCE_ID}:{line}", SOURCE_ID, line, subject, payload)
        event.update(
            source_record_id=f"2027:{subject}:{row['round']}:{phase}",
            source_record_url=SOURCE_URL,
            qualification_id=identifier, qualification_type="국가전문자격",
            exam_title=f"2027년 {subject} 제{row['round']}회 상시검정 {phase_raw}",
            exam_kind="상시검정", round_label=f"{subject} 제{row['round']}회 {phase_raw}",
            phase=phase, phase_raw=phase_raw,
            schedule_year="2027", schedule_year_basis="official_exam_date",
            registration_start=row["registration_start"],
            registration_end=row["registration_end"],
            online_registration_raw=row["registration_raw"],
            online_registration_start=row["registration_start"],
            online_registration_end=row["registration_end"],
            exam_date_raw=row["exam_raw"], exam_start=row["exam_start"],
            exam_end=row["exam_start"], result_date=row["result_date"],
        )
        output.append(event)

    for row in common_rows:
        for subject, identifier in NON_AVIATION_SUBJECTS:
            append(subject, identifier, row)
    for row in aviation_rows:
        append(AVIATION_SUBJECT, "NP:무선통신사", row)
    if len(output) != 72 or len({event["source_record_id"] for event in output}) != 72:
        raise ValueError("The KCA 2027 professional schedule must yield 72 distinct events")
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    common_rows, aviation_rows = official_rows()
    with sqlite3.connect(DB, timeout=30) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        events = build_events(common_rows, aviation_rows, connection)
        captured_at = datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds")
        report = {
            "source_id": SOURCE_ID, "official_url": SOURCE_URL,
            "retrieved_at_kst": captured_at, "html_sha256": HTML_SHA256,
            "raw_snapshot": str(HTML.relative_to(ROOT)).replace("\\", "/"),
            "common_six_rounds": len(common_rows), "aviation_phase_rows": len(aviation_rows),
            "qualification_ids": sorted({event["qualification_id"] for event in events}),
            "subjects": sorted({event["qualification_name"] for event in events}),
            "exam_events": len(events),
            "reserve_day_policy": "The aviation table labels a second day 예비. Only the primary day populates exam_start/exam_end; the reserve day remains in exam_date_raw and raw_payload_json.",
            "source_weekday_typo": "Six-subject round 3 registration prints 3.22(화); 2027-03-22 is Monday. Calendar date retained, weekday discarded.",
            "applied": args.apply,
        }
        if args.apply:
            with connection:
                upsert_source(connection, {
                    "id": SOURCE_ID,
                    "title": "한국방송통신전파진흥원 2027년 국가전문자격 상시검정 시행일정",
                    "provider": PROVIDER, "source_url": SOURCE_URL,
                    "raw_path": report["raw_snapshot"], "retrieved_at_kst": captured_at,
                    "source_modified_at": None, "sha256": HTML_SHA256,
                    "rows": len(common_rows) + len(aviation_rows),
                })
                connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
                connection.executemany(INSERT_EVENT, events)
        AUDIT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
