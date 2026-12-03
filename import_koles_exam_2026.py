"""Import the two published course exam calendars at 한국평생교육인증원 koles.kr."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
HTML = ROOT / "raw" / "koles_exam_2026_20261125.html"
AUDIT = ROOT / "audit_koles_exam_2026.json"
SOURCE_ID = "koles-2026-course-exam-windows"
SOURCE_URL = "https://www.koles.kr/sub5_4.asp"
ISSUER = "한국평생교육인증원"
EXPECTED_SHA256 = "478e93ae9aee6acb03f2ae8625011f9d78665302d8122302c611566639e87686"
AS_OF = date(2026, 11, 25)
COURSES = {4: ("인성지도사", "P:2015-001844"),
           5: ("건강관리사", "P:2021-000238")}


def official_windows() -> dict[int, list[dict]]:
    raw = HTML.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED_SHA256:
        raise ValueError("Official koles source changed; recheck before importing")
    page = BeautifulSoup(raw, "html.parser", from_encoding="euc-kr")
    tables = [table for table in page.find_all("table")
              if "2026년 도 시 험 일 정" in " ".join(table.get_text(" ", strip=True).split())]
    if not tables:
        raise ValueError("Official koles 2026 exam calendar not found")
    rows = tables[-1].find_all("tr")
    if len(rows) != 56:
        raise ValueError(f"Unexpected calendar row count: {len(rows)}")
    headings = [cell.get_text(" ", strip=True)
                for cell in rows[1].find_all(["td", "th"])]
    if headings != ["과정", "인성지도사", "건강관리사", ""]:
        raise ValueError(f"Unexpected course headings: {headings}")
    windows: dict[int, list[dict]] = {4: [], 5: []}
    for expected_cohort, row in enumerate(rows[4:], start=1):
        cells = [cell.get_text(" ", strip=True) for cell in row.find_all(["td", "th"])]
        if len(cells) != 7 or cells[0] != f"{expected_cohort}반":
            raise ValueError(f"Unexpected cohort row {expected_cohort}")
        for weeks in (4, 5):
            column = 2 * (weeks - 4) + 1
            start = date.fromisoformat(cells[column])
            end = date.fromisoformat(cells[column + 1])
            if end < start or (end - start).days != 14:
                raise ValueError(f"Unexpected exam period for cohort {expected_cohort}")
            if end >= AS_OF:
                windows[weeks].append({
                    "weeks": weeks, "cohort": expected_cohort,
                    "exam_start": start.isoformat(), "exam_end": end.isoformat(),
                })
    if {weeks: len(group) for weeks, group in windows.items()} != {4: 9, 5: 10}:
        raise ValueError("Unexpected future exam windows")
    return windows


def catalog_identities(connection: sqlite3.Connection) -> None:
    for name, identifier in COURSES.values():
        rows = connection.execute(
            "SELECT id FROM qualification WHERE id=? AND family='private' "
            "AND name=? AND status='등록완료' AND managing_body=? "
            "AND website IN ('https://www.koles.kr/', 'https://koles.kr/')",
            (identifier, name, ISSUER),
        ).fetchall()
        if rows != [(identifier,)]:
            raise ValueError(f"Current PQI registration mismatch: {name}")


def build_events(windows: dict[int, list[dict]]) -> list[dict]:
    events: list[dict] = []
    for weeks, (name, identifier) in COURSES.items():
        for window in windows[weeks]:
            cohort = window["cohort"]
            event = empty_event(
                f"{SOURCE_ID}:{identifier}:{weeks}:{cohort}", SOURCE_ID,
                len(events) + 1, name, {"course": name, **window},
            )
            event.update(
                source_record_id=f"{identifier}:{weeks}w:{cohort}",
                source_record_url=SOURCE_URL,
                qualification_id=identifier,
                qualification_type="등록민간자격",
                exam_title=f"{name} {cohort}반 시험기간 (해당 수강반, 등급 미구분)",
                exam_kind="과정별 시험기간, 등급 미구분",
                round_label=f"{cohort}반 {weeks}주 과정",
                phase="unspecified",
                phase_raw="시험기간",
                schedule_year=window["exam_start"][:4],
                schedule_year_basis="official_issuer_schedule",
                exam_date_raw=f"{window['exam_start']}~{window['exam_end']}",
                exam_start=window["exam_start"],
                exam_end=window["exam_end"],
            )
            events.append(event)
    if len(events) != 19 or len({event["id"] for event in events}) != 19:
        raise ValueError("Unexpected event count")
    return events


def import_events(connection: sqlite3.Connection, events: list[dict]) -> None:
    connection.execute("PRAGMA foreign_keys=ON")
    source = {
        "id": SOURCE_ID, "title": "한국평생교육인증원 koles.kr 2026년도 과정별 시험일정",
        "provider": ISSUER, "source_url": SOURCE_URL,
        "raw_path": str(HTML.relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "source_modified_at": None, "sha256": EXPECTED_SHA256, "rows": len(events),
    }
    with connection:
        upsert_source(connection, source)
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, events)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    windows = official_windows()
    with sqlite3.connect(args.database, timeout=30) as connection:
        catalog_identities(connection)
        events = build_events(windows)
        if args.do_import:
            import_events(connection, events)
    audit = {
        "source_url": SOURCE_URL, "source_sha256": EXPECTED_SHA256,
        "as_of_kst": AS_OF.isoformat(),
        "matched_current_registrations": {name: identifier for name, identifier in COURSES.values()},
        "future_exam_windows_by_course_duration": {str(k): len(v) for k, v in windows.items()},
        "linked_event_rows": len(events),
        "grade_note": "Official exam periods do not separate grades and depend on course cohort.",
        "imported": args.do_import,
    }
    AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(audit, ensure_ascii=False))


if __name__ == "__main__":
    main()
