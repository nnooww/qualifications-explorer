"""Import KIDI's published 2026 insurance exam dates by qualification and stage.

The 2026 exams are historical as of 2026-12-01. The official annual schedule
contains no 2027 dates, so this importer does not create a future exam.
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
SNAPSHOT = ROOT / "raw" / "kidi_insurance_exam_schedule_2026_20261201.html"
AUDIT = ROOT / "audit_kidi_insurance_2026_20261201.json"
SOURCE_ID = "kidi-insurance-exams-2026"
SOURCE_URL = "https://certi.kidi.or.kr:10443/exam/exam-guide/schedule"
EXPECTED_SHA256 = "c37244c07fdb0b6ffcd11e4ea2f23b7289dd411a9ae8ed7472b856d8d079ab6d"


def parse_dates(value: str) -> list[str]:
    matches = re.findall(r"(\d{4})\.\s*(\d{1,2})\.\s*(\d{1,2})\.", value)
    return [date(*map(int, match)).isoformat() for match in matches]


def official_rows() -> list[dict]:
    raw = SNAPSHOT.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED_SHA256:
        raise ValueError("KIDI official HTML changed; review before importing")
    soup = BeautifulSoup(raw.decode("utf-8"), "html.parser")
    if "보험개발원" not in soup.title.get_text() or "2027" in soup.get_text(" ", strip=True):
        raise ValueError("Unexpected KIDI source identity or a newer year appeared")
    tables = soup.select("table")
    if len(tables) != 3:
        raise ValueError(f"Expected three KIDI annual schedule tables, got {len(tables)}")
    rows = [
        [[cell.get_text(" ", strip=True) for cell in tr.find_all(["th", "td"])]
         for tr in table.find_all("tr")]
        for table in tables
    ]
    for table in rows:
        if any(len(row) != 2 for row in table) or table[0][0] != "일자":
            raise ValueError("Unexpected KIDI table layout")
    if not all(("제49회" in tables[i].get_text(" ", strip=True) for i in (0, 1))):
        raise ValueError("Expected 49th first and second stage tables")
    if "제32회 보험중개사" not in tables[2].get_text(" ", strip=True):
        raise ValueError("Expected 32nd insurance broker table")

    def row(table: int, index: int, keyword: str, count: int) -> tuple[str, str, list[str]]:
        raw_date, detail = rows[table][index]
        dates = parse_dates(raw_date)
        if keyword not in detail or len(dates) != count:
            raise ValueError(f"Unexpected KIDI row {table}/{index}: {rows[table][index]}")
        return raw_date, detail, dates

    first_reg = row(0, 3, "응시원서 교부 및 접수", 2)
    first_exam = row(0, 4, "시험실시", 1)
    first_result = row(0, 5, "합격자발표", 1)
    second_reg = row(1, 3, "응시원서 교부 및 접수", 2)
    second_actuary_3 = row(1, 4, "보험계리사 3과목", 1)
    second_other = row(1, 5, "손해사정사 전과목", 1)
    if "보험계리사 2과목" not in second_other[1]:
        raise ValueError("Actuary second-day subjects missing")
    second_result = row(1, 6, "합격자발표", 1)
    broker_reg = row(2, 2, "응시원서 교부 및 접수", 2)
    broker_exam = row(2, 3, "시험실시", 1)
    broker_result = row(2, 4, "합격자발표", 1)

    # These dates were manually checked against the official table. A change
    # needs a fresh snapshot and review instead of silently changing the DB.
    actual = {
        "first": (first_reg[2], first_exam[2], first_result[2]),
        "second": (second_reg[2], second_actuary_3[2], second_other[2], second_result[2]),
        "broker": (broker_reg[2], broker_exam[2], broker_result[2]),
    }
    expected = {
        "first": (["2026-02-24", "2026-02-27"], ["2026-04-12"], ["2026-05-29"]),
        "second": (["2026-06-09", "2026-06-12"], ["2026-07-25"], ["2026-07-26"], ["2026-09-18"]),
        "broker": (["2026-10-13", "2026-10-16"], ["2026-11-15"], ["2026-12-18"]),
    }
    if actual != expected:
        raise ValueError(f"Reviewed official dates changed: {actual}")

    def record(name: str, round_label: str, stage: str, group: str,
               registration: tuple[str, str, list[str]], exam: tuple[str, str, list[str]],
               result: tuple[str, str, list[str]]) -> dict:
        return {
            "qualification_id": f"NP:{name}", "qualification_name": name,
            "round_label": round_label, "stage": stage, "subject_group": group,
            "registration_start": registration[2][0],
            "registration_end": registration[2][1],
            "registration_raw": registration[0],
            "registration_description": registration[1],
            "exam_date": exam[2][0], "exam_date_raw": exam[0],
            "exam_description": exam[1],
            "result_date": result[2][0], "result_date_raw": result[0],
        }

    return [
        record("보험계리사", "제49회", "제1차시험", "", first_reg, first_exam, first_result),
        record("손해사정사", "제49회", "제1차시험", "", first_reg, first_exam, first_result),
        record("보험계리사", "제49회", "제2차시험", "3과목", second_reg, second_actuary_3, second_result),
        record("보험계리사", "제49회", "제2차시험", "2과목", second_reg, second_other, second_result),
        record("손해사정사", "제49회", "제2차시험", "전과목", second_reg, second_other, second_result),
        record("보험중개사", "제32회", "시험", "", broker_reg, broker_exam, broker_result),
    ]


def build_events(rows: list[dict]) -> list[dict]:
    events = []
    for number, raw in enumerate(rows, start=1):
        title = f"2026년 {raw['round_label']} {raw['qualification_name']} {raw['stage']}"
        if raw["subject_group"]:
            title += f" ({raw['subject_group']})"
        event = empty_event(
            f"{SOURCE_ID}:{number}", SOURCE_ID, number,
            raw["qualification_name"], raw,
        )
        event.update(
            source_record_id=f"2026:{number}", source_record_url=SOURCE_URL,
            qualification_id=raw["qualification_id"],
            qualification_type="국가전문자격", exam_title=title,
            exam_kind="보험전문인 시험", round_label=raw["round_label"],
            phase="unspecified", phase_raw=raw["stage"],
            schedule_year="2026", schedule_year_basis="official_issuer_notice",
            registration_start=raw["registration_start"],
            registration_end=raw["registration_end"],
            online_registration_raw=raw["registration_raw"],
            online_registration_start=raw["registration_start"],
            online_registration_end=raw["registration_end"],
            exam_date_raw=raw["exam_date_raw"],
            exam_start=raw["exam_date"], exam_end=raw["exam_date"],
            result_date=raw["result_date"],
        )
        events.append(event)
    return events


def import_events(connection: sqlite3.Connection, events: list[dict]) -> None:
    connection.execute("PRAGMA foreign_keys=ON")
    for event in events:
        identity = connection.execute(
            "SELECT name, family FROM qualification WHERE id=?",
            (event["qualification_id"],),
        ).fetchone()
        if identity != (event["qualification_name"], "national_professional"):
            raise ValueError(f"Catalog identity changed for {event['qualification_id']}: {identity}")
        duplicate = connection.execute(
            "SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=? "
            "AND source_id<>? LIMIT 1",
            (event["qualification_id"], event["exam_start"], SOURCE_ID),
        ).fetchone()
        if duplicate:
            raise ValueError(f"Another source already supplied {event['id']}: {duplicate}")
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "2026년도 보험전문인 연간시험일정",
            "provider": "보험개발원", "source_url": SOURCE_URL,
            "raw_path": str(SNAPSHOT.relative_to(ROOT)).replace("\\", "/"),
            "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
            "source_modified_at": None, "sha256": EXPECTED_SHA256,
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
        with sqlite3.connect(args.database, timeout=60) as connection:
            import_events(connection, events)
    args.audit_output.write_text(json.dumps({
        "source_url": SOURCE_URL,
        "source_sha256": EXPECTED_SHA256,
        "source_path": str(SNAPSHOT.relative_to(ROOT)).replace("\\", "/"),
        "source_checked_at_kst": "2026-12-01",
        "future_2027_exam_dates_on_source": 0,
        "historical_events": len(events),
        "rows": rows,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
