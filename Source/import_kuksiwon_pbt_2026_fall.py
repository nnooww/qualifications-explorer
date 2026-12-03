"""Import the still-upcoming 2026 PBT dates from Kuksiwon's official plan.

The 2026-07-21 HWP covers autumn 2026 and spring 2027. Its converted HTML is
kept beside the original and both hashes are checked. Already-imported 2027
profession dates, past practical stages, and past exams are not duplicated.
"""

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
HWP = ROOT / "raw" / "kuksiwon_pbt_2026_2027_plan.hwp"
HTML = ROOT / "raw" / "kuksiwon_pbt_2026_2027_plan_converted.html"
AUDIT = ROOT / "audit_kuksiwon_pbt_2026_fall.json"
SOURCE_ID = "kuksiwon-2026-fall-pbt"
SOURCE_URL = "https://www.kuksiwon.or.kr/notice/brd/m_51/view.do?etc1=21&itm_seq_1=1&seq=3977"
HWP_SHA256 = "718f1d087972f682d74e830e052b2b6684099421b953728d78c15b86c685b19e"
HTML_SHA256 = "a02b4cb90812127ceba03f3b6eb63aff80c4ee484035cf5cbfd9ac2be7748968"
FULL_DATE = re.compile(r"(\d{4})\.\s*(\d{1,2})\.\s*(\d{1,2})\.")
SHORT_END = re.compile(r"~\s*(\d{1,2})\.\s*(\d{1,2})\.")

# Official plan table row, qualification title in that row, phase, expected day.
# The emergency-rescuer written stage is the next line after its practical row.
TARGETS = (
    (2, 2, "치과기공사", "written", "2026-11-28"),
    (3, 4, "응급구조사", "written", "2026-11-28"),
    (5, 5, "의지·보조기기사", "written", "2026-11-28"),
    (7, 7, "작업치료사", "written", "2026-12-05"),
    (8, 8, "보건의료정보관리사", "written", "2026-12-05"),
    (9, 9, "임상병리사", "written", "2026-12-13"),
    (10, 10, "물리치료사", "written", "2026-12-13"),
    (11, 11, "치과위생사", "written", "2026-12-13"),
    (12, 12, "방사선사", "written", "2026-12-19"),
    (13, 13, "영양사", "written", "2026-12-19"),
)


def checked_bytes(path: Path, digest: str) -> bytes:
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"Official Kuksiwon plan changed: {path.name}")
    return data


def iso_date(text: str) -> str:
    match = FULL_DATE.search(text)
    if not match:
        raise ValueError(f"No complete date in official Kuksiwon field: {text!r}")
    return date(*map(int, match.groups())).isoformat()


def registration_period(text: str) -> tuple[str, str]:
    start = iso_date(text)
    end_match = SHORT_END.search(text)
    if not end_match:
        raise ValueError(f"No registration end in official field: {text!r}")
    end = date(int(start[:4]), *map(int, end_match.groups())).isoformat()
    if start > end:
        raise ValueError("Kuksiwon registration end precedes start")
    return start, end


def official_rows() -> list[dict]:
    checked_bytes(HWP, HWP_SHA256)
    html = BeautifulSoup(checked_bytes(HTML, HTML_SHA256), "html.parser")
    tables = html.find_all("table")
    if len(tables) != 17:
        raise ValueError("Kuksiwon HWP conversion table count changed")
    table = tables[1]
    records = [
        [cell.get_text(" ", strip=True) for cell in tr.find_all(["th", "td"], recursive=False)]
        for tr in table.find_all("tr")
    ]
    if records[0] != ["시험직종(횟수)", "응시원서 접수기간", "응시수수료",
                      "시험장 공고일", "시험일", "합격자발표 예정일", "필기시험 지역 *"]:
        raise ValueError("Kuksiwon schedule table header changed")
    rows = []
    for title_index, date_index, name, phase, expected_day in TARGETS:
        title_fields = records[title_index]
        date_fields = records[date_index]
        normalized_title = re.sub(r"[^가-힣\d]", "", title_fields[0])
        if re.sub(r"[^가-힣\d]", "", name) not in normalized_title:
            raise ValueError(f"Unexpected Kuksiwon row for {name}: {title_fields[0]}")
        round_match = re.search(r"제(\d+)회", title_fields[0])
        if not round_match:
            raise ValueError(f"No official round in {title_fields[0]}")
        registration_start, registration_end = registration_period(title_fields[1])
        if date_index == 4:  # Written stage of 2급 응급구조사.
            exam_field, result_field = date_fields[1:3]
        else:
            exam_field, result_field = date_fields[4:6]
        if name == "치과위생사":
            exam_field = exam_field.split("필기:", 1)[1]
            result_field = result_field.split("필기:", 1)[1]
        exam_day = iso_date(exam_field)
        result_day = iso_date(result_field)
        if exam_day != expected_day or not (registration_end < exam_day < result_day):
            raise ValueError(f"Reviewed Kuksiwon day or ordering changed for {name}")
        rows.append({
            "name": name, "round": int(round_match[1]), "phase": phase,
            "registration_start": registration_start,
            "registration_end": registration_end,
            "exam_date": exam_day, "result_date": result_day,
            "source_table_row": title_index, "source_stage_row": date_index,
        })
    if len(rows) != 10:
        raise ValueError("Expected ten still-upcoming autumn PBT events")
    return rows


def build_events(rows: list[dict], connection: sqlite3.Connection) -> list[dict]:
    events = []
    for source_row, row in enumerate(rows, start=1):
        identifier = "NP:" + row["name"]
        identity = connection.execute(
            "SELECT id,name,family,status FROM qualification WHERE id=?", (identifier,),
        ).fetchone()
        if identity != (identifier, row["name"], "national_professional", None):
            raise ValueError(f"Current Kuksiwon catalog match changed: {identity}")
        if connection.execute(
            "SELECT 1 FROM exam_event WHERE qualification_id=? AND exam_start=? "
            "AND phase=? AND source_id<>? LIMIT 1",
            (identifier, row["exam_date"], row["phase"], SOURCE_ID),
        ).fetchone():
            raise ValueError(f"An existing source already describes {row['name']} {row['exam_date']}")
        event = empty_event(
            f"{SOURCE_ID}:{source_row}", SOURCE_ID, source_row, row["name"], row,
        )
        displayed_name = "2급 응급구조사" if row["name"] == "응급구조사" else row["name"].replace("·", " 및 ")
        event.update(
            source_record_id=f"3977:table:2:row:{row['source_stage_row']}",
            source_record_url=SOURCE_URL,
            qualification_id=identifier,
            qualification_type="국가전문자격",
            exam_title=f"2026년도 제{row['round']}회 {displayed_name} 국가시험 필기",
            exam_kind="국가시험",
            round_label=f"제{row['round']}회",
            phase=row["phase"],
            phase_raw="필기",
            schedule_year="2026",
            schedule_year_basis="official_exam_date",
            registration_start=row["registration_start"],
            registration_end=row["registration_end"],
            online_registration_raw=(
                f"{row['registration_start']}~{row['registration_end']}"
            ),
            online_registration_start=row["registration_start"],
            online_registration_end=row["registration_end"],
            exam_date_raw=row["exam_date"],
            exam_start=row["exam_date"],
            exam_end=row["exam_date"],
            result_date=row["result_date"],
        )
        events.append(event)
    return events


def apply(connection: sqlite3.Connection, events: list[dict]) -> None:
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "2026년도 하반기 및 2027년도 상반기 보건의료인국가시험 PBT 시행계획",
            "provider": "한국보건의료인국가시험원",
            "source_url": SOURCE_URL,
            "raw_path": str(HWP.relative_to(ROOT)).replace("\\", "/"),
            "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
            "source_modified_at": "2026-07-21",
            "sha256": HWP_SHA256,
            "rows": len(events),
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, events)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    rows = official_rows()
    with sqlite3.connect(args.database, timeout=30) as connection:
        events = build_events(rows, connection)
        if args.apply:
            apply(connection, events)
    AUDIT.write_text(json.dumps({
        "source_url": SOURCE_URL, "source_modified_at": "2026-07-21",
        "hwp_sha256": HWP_SHA256, "converted_html_sha256": HTML_SHA256,
        "events": rows, "omitted": [
            "2026-11-21 위생사 시험은 2026-11-25 기준 이미 지남",
            "2027-01-22 간호사, 2027-02-13 의지보조기기사 실기는 다른 공식 출처에 이미 저장됨",
        ], "applied": args.apply,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"applied": args.apply, "events": len(events),
                      "qualifications": len({e['qualification_id'] for e in events})}))


if __name__ == "__main__":
    main()
