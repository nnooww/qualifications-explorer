"""Import published 2026 course exam windows from 한국평생교육인증원.

The official page lists cohorts and separate exam windows for 4, 5 and 6 week
courses. It does not identify an exam grade or a result date, so neither is
inferred. Only current PQI registrations whose official website is npkoles.kr
and whose names match the course list exactly are linked.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
HTML = ROOT / "raw" / "npkoles_exam_2026_20261125.html"
AUDIT = ROOT / "audit_npkoles_exam_2026.json"
SOURCE_ID = "npkoles-2026-course-exam-windows"
SOURCE_URL = "https://www.npkoles.kr/sub5_4.asp"
ISSUER = "한국평생교육인증원"
EXPECTED_SHA256 = "6741beaeb181f2f8639f1f65d39c6a3a3cb270d69e0837ed18c16507e42ff21a"
AS_OF = date(2026, 11, 25)
GROUP_SIZES = {4: 13, 5: 116, 6: 3}


def official_calendar() -> tuple[dict[int, list[str]], dict[int, list[dict]]]:
    raw = HTML.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED_SHA256:
        raise ValueError("Official npkoles source changed; recheck before importing")
    page = BeautifulSoup(raw, "html.parser", from_encoding="euc-kr")
    tables = [table for table in page.find_all("table")
              if "2026년 도 시 험 일 정" in " ".join(table.get_text(" ", strip=True).split())]
    if not tables:
        raise ValueError("Official 2026 exam calendar table not found")
    table = tables[-1]
    rows = table.find_all("tr")
    if len(rows) != 56:
        raise ValueError(f"Unexpected calendar row count: {len(rows)}")
    header = rows[1].find_all(["td", "th"])
    if len(header) != 4 or header[0].get_text(" ", strip=True) != "과정":
        raise ValueError("Unexpected course-group header")
    names: dict[int, list[str]] = {}
    for weeks in (4, 5, 6):
        strings = header[weeks - 3].stripped_strings
        names[weeks] = [part.strip() for value in strings for part in value.split(",")
                        if part.strip() and "더보기" not in part]
        if len(names[weeks]) != GROUP_SIZES[weeks] or len(set(names[weeks])) != len(names[weeks]):
            raise ValueError(f"Unexpected {weeks}-week course list")
    if len({name for group in names.values() for name in group}) != sum(GROUP_SIZES.values()):
        raise ValueError("A course appears in more than one duration group")
    windows: dict[int, list[dict]] = {4: [], 5: [], 6: []}
    for expected_cohort, tr in enumerate(rows[4:], start=1):
        cells = [cell.get_text(" ", strip=True) for cell in tr.find_all(["td", "th"])]
        if len(cells) != 7 or not re.fullmatch(r"\d+반", cells[0]):
            raise ValueError(f"Unexpected cohort row {expected_cohort}")
        cohort = int(cells[0][:-1])
        if cohort != expected_cohort:
            raise ValueError(f"Missing or duplicate cohort {expected_cohort}")
        for weeks in (4, 5, 6):
            column = 2 * (weeks - 4) + 1
            start, end = date.fromisoformat(cells[column]), date.fromisoformat(cells[column + 1])
            if end < start or (end - start).days != 14:
                raise ValueError(f"Unexpected {weeks}-week exam window for cohort {cohort}")
            if end >= AS_OF:
                windows[weeks].append({
                    "weeks": weeks, "cohort": cohort,
                    "exam_start": start.isoformat(), "exam_end": end.isoformat(),
                })
    if {weeks: len(group) for weeks, group in windows.items()} != {4: 9, 5: 10, 6: 11}:
        raise ValueError("Published future window counts changed")
    return names, windows


def catalog_matches(connection: sqlite3.Connection, names: dict[int, list[str]]) -> tuple[dict[str, str], list[str]]:
    rows = connection.execute(
        "SELECT id,name,website FROM qualification "
        "WHERE family='private' AND status='등록완료' AND managing_body=?",
        (ISSUER,),
    ).fetchall()
    by_name: dict[str, list[str]] = {}
    for identifier, name, website in rows:
        if urlparse(website or "").hostname in {"npkoles.kr", "www.npkoles.kr"}:
            by_name.setdefault(name, []).append(identifier)
    matched: dict[str, str] = {}
    unresolved: list[str] = []
    for name in (name for group in names.values() for name in group):
        candidates = by_name.get(name, [])
        if len(candidates) == 1:
            matched[name] = candidates[0]
        else:
            unresolved.append(name)
    if len(matched) != 131 or unresolved != ["CS고객관리전문가"]:
        raise ValueError(f"Official course identities changed: {len(matched)} mapped, {unresolved}")
    return matched, unresolved


def build_events(names: dict[int, list[str]], windows: dict[int, list[dict]],
                 matched: dict[str, str]) -> list[dict]:
    events: list[dict] = []
    for weeks in (4, 5, 6):
        for name in names[weeks]:
            identifier = matched.get(name)
            if not identifier:
                continue
            for window in windows[weeks]:
                cohort = window["cohort"]
                raw = {"course": name, **window}
                event = empty_event(
                    f"{SOURCE_ID}:{identifier}:{weeks}:{cohort}",
                    SOURCE_ID, len(events) + 1, name, raw,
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
    if len(events) != 1300 or len({event["id"] for event in events}) != 1300:
        raise ValueError(f"Unexpected generated event count: {len(events)}")
    return events


def import_events(connection: sqlite3.Connection, events: list[dict]) -> None:
    connection.execute("PRAGMA foreign_keys=ON")
    source = {
        "id": SOURCE_ID,
        "title": "한국평생교육인증원 2026년도 과정별 시험일정",
        "provider": ISSUER,
        "source_url": SOURCE_URL,
        "raw_path": str(HTML.relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "source_modified_at": None,
        "sha256": EXPECTED_SHA256,
        "rows": len(events),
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
    names, windows = official_calendar()
    with sqlite3.connect(args.database, timeout=30) as connection:
        matched, unresolved = catalog_matches(connection, names)
        events = build_events(names, windows, matched)
        if args.do_import:
            import_events(connection, events)
    audit = {
        "source_url": SOURCE_URL,
        "source_sha256": EXPECTED_SHA256,
        "as_of_kst": AS_OF.isoformat(),
        "official_calendar_cohorts": 52,
        "listed_courses": sum(len(group) for group in names.values()),
        "matched_current_registrations": len(matched),
        "unresolved_courses": unresolved,
        "future_exam_windows_by_course_duration": {str(k): len(v) for k, v in windows.items()},
        "linked_event_rows": len(events),
        "grade_note": "The official schedule does not separate grades; each period is a course cohort exam window.",
        "imported": args.do_import,
    }
    AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in audit.items() if key != "unresolved_courses"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
