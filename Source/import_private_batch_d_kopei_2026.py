"""Import cohort exam windows from both registered psychology issuer sites.

The two sites use the same issuer name but different PQI registration numbers.
Each site's course list is joined only to that site's official qualification
list and then to the matching current PQI registration.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
AS_OF = date(2026, 11, 27)
KST = timezone(timedelta(hours=9))
ISSUER = "한국심리교육협회"
AUDIT = ROOT / "audit_private_batch_d_kopei_20261127.json"
PQI_AUDIT = ROOT / "audit_private_batch_d_20261125.json"
SITES = (
    {
        "host": "npkopei.kr",
        "source_id": "npkopei-2026-course-exam-windows",
        "schedule_url": "https://npkopei.kr/sub5_4_2026.asp",
        "schedule_raw": "raw/private_batch_d_kopei_2026_exam_schedule_20261127.html",
        "schedule_sha256": "aac4fe6c1f974079015e925018eacf6b2878804fd0e2acbd3c618226a71f9090",
        "qualifications_url": "https://npkopei.kr/sub5_2.asp",
        "qualifications_raw": "raw/private_batch_d_npkopei_qualifications_20261127.html",
        "qualifications_sha256": "c6450aeaaefd0ef0b9f1633e755cd9c0cd9b8d24cec9f66d7ac3ec083d4e1b2f",
        "registered_count": 33,
        "listed_count": 38,
        "event_count": 330,
    },
    {
        "host": "kopei.kr",
        "source_id": "kopei-2026-course-exam-windows",
        # The legacy site's filename says 2025, but the page heading says 2026.
        "schedule_url": "https://kopei.kr/sub5_4_2025.asp",
        "schedule_raw": "raw/private_batch_d_kopei_old_2026_exam_schedule_20261127.html",
        "schedule_sha256": "38b08e8e57bdefba78270cb667887b42071b506fa50e9a3a92818d15c770f617",
        "qualifications_url": "https://kopei.kr/sub5_2.asp",
        "qualifications_raw": "raw/private_batch_d_kopei_old_qualifications_20261127.html",
        "qualifications_sha256": "aa54c26261894f3c58c20d7181dfaacc23972c0c856dbed72b41c3449c56bafe",
        "registered_count": 4,
        "listed_count": 4,
        "event_count": 41,
    },
)


def pinned_page(path: str, expected_sha256: str) -> BeautifulSoup:
    content = (ROOT / path).read_bytes()
    actual = hashlib.sha256(content).hexdigest()
    if actual != expected_sha256:
        raise ValueError(f"Official source changed: {path}: {actual}")
    return BeautifulSoup(content, "html.parser", from_encoding="euc-kr")


def group_names_and_windows(page: BeautifulSoup, expected_count: int):
    rows = []
    for tr in page.find_all("tr"):
        cells = tr.find_all(["td", "th"], recursive=False)
        if not cells:
            continue
        rows.append((tr, cells, [cell.get_text(" ", strip=True) for cell in cells]))
    heading = [record for record in rows if record[2][0] == "과정"]
    if len(heading) != 1 or len(heading[0][1]) != 4:
        raise ValueError("Expected one 4/5/6-week course heading")
    text = page.get_text(" ", strip=True)
    if "2026년도" not in text or "시험일정" not in text:
        raise ValueError("Official 2026 exam heading missing")
    names: dict[int, list[str]] = {}
    for weeks, cell in zip((4, 5, 6), heading[0][1][1:]):
        names[weeks] = [part.strip() for value in cell.stripped_strings
                        for part in value.split(",") if part.strip()]
    all_names = [name for values in names.values() for name in values]
    if len(all_names) != expected_count or len(set(all_names)) != expected_count:
        raise ValueError(f"Unexpected course names: {len(all_names)}")
    windows: dict[int, list[dict]] = {4: [], 5: [], 6: []}
    cohorts = [values for _, cells, values in rows
               if len(cells) == 7 and re.fullmatch(r"\d+반", values[0])]
    if len(cohorts) != 52:
        raise ValueError(f"Expected 52 cohorts, found {len(cohorts)}")
    for expected_cohort, values in enumerate(cohorts, 1):
        cohort = int(values[0][:-1])
        if cohort != expected_cohort:
            raise ValueError(f"Cohort order changed: {cohort}")
        for weeks in (4, 5, 6):
            column = 1 + 2 * (weeks - 4)
            start = date.fromisoformat(values[column])
            end = date.fromisoformat(values[column + 1])
            if end < start or (end - start).days != 14:
                raise ValueError(f"Unexpected exam window for cohort {cohort}, {weeks}w")
            if end >= AS_OF and names[weeks]:
                windows[weeks].append({
                    "weeks": weeks, "cohort": cohort,
                    "exam_start": start.isoformat(),
                    "exam_end": end.isoformat(),
                })
    if any(len(windows[weeks]) != expected for weeks, expected in ((4, 9), (5, 10), (6, 11))
           if names[weeks]):
        raise ValueError("Published future window count changed")
    return names, windows


def official_registrations(page: BeautifulSoup, expected_count: int) -> dict[str, str]:
    rows: dict[str, str] = {}
    for tr in page.find_all("tr"):
        cells = [cell.get_text(" ", strip=True)
                 for cell in tr.find_all(["td", "th"], recursive=False)]
        if len(cells) < 3 or not re.fullmatch(r"\d{4}-\d{4,6}", cells[2]):
            continue
        name, number = cells[0], cells[2]
        if name in rows or number in rows.values():
            raise ValueError("Duplicate official qualification name or registration")
        rows[name] = number
    if len(rows) != expected_count or ISSUER not in page.get_text(" ", strip=True):
        raise ValueError(f"Unexpected official issuer qualification list: {len(rows)}")
    return rows


def linked_registrations(connection: sqlite3.Connection, site: dict,
                         names: dict[int, list[str]], registrations: dict[str, str],
                         pqi_items: dict[str, dict]) -> tuple[dict[str, dict], list[str]]:
    listed = {name for group in names.values() for name in group}
    unresolved = sorted(listed - set(registrations))
    linked = {}
    for name, number in registrations.items():
        if name not in listed:
            raise ValueError(f"Registered course missing from schedule: {name}")
        rows = connection.execute(
            "SELECT id,name,registration_number,managing_body,website,status "
            "FROM qualification WHERE family='private' AND registration_number=?",
            (number,),
        ).fetchall()
        if len(rows) != 1:
            raise ValueError(f"Current PQI registration not unique: {number}")
        row = dict(rows[0])
        host = (urlsplit(row["website"] or "").hostname or "").removeprefix("www.")
        if (row["name"] != name or row["registration_number"] != number
                or row["managing_body"] != ISSUER or row["status"] != "등록완료"
                or host != site["host"]):
            raise ValueError(f"Official site/PQI identity mismatch: {row}")
        pqi = pqi_items.get(row["id"])
        if (not pqi or pqi["name"] != name or pqi["registration_number"] != number
                or pqi["issuer"] != ISSUER or pqi["status"] == "pqi_detail_check_failed"):
            raise ValueError(f"Archived official PQI detail mismatch: {number}")
        linked[name] = row
    return linked, unresolved


def make_events(site: dict, names: dict[int, list[str]],
                windows: dict[int, list[dict]], linked: dict[str, dict]) -> list[dict]:
    events = []
    for weeks in (4, 5, 6):
        for name in names[weeks]:
            row = linked.get(name)
            if not row:
                continue
            for window in windows[weeks]:
                cohort = window["cohort"]
                identifier = row["id"]
                source_record_id = f"{identifier}:{weeks}w:{cohort}"
                payload = {"course": name, **window,
                           "registration_number": row["registration_number"]}
                event = empty_event(
                    f"{site['source_id']}:{source_record_id}", site["source_id"],
                    len(events) + 1, name, payload,
                )
                event.update(
                    source_record_id=source_record_id,
                    source_record_url=site["schedule_url"],
                    qualification_id=identifier,
                    qualification_type="등록민간자격",
                    exam_title=f"{name} {cohort}반 {weeks}주 과정 시험기간 (해당 수강반, 등급 미구분)",
                    exam_kind="과정별 시험기간, 등급 미구분",
                    round_label=f"{cohort}반 {weeks}주 과정",
                    phase="unspecified",
                    phase_raw="시험기간",
                    schedule_year=window["exam_start"][:4],
                    schedule_year_basis="official_issuer_cohort_exam_window",
                    exam_date_raw=f"{window['exam_start']}~{window['exam_end']}",
                    exam_start=window["exam_start"],
                    exam_end=window["exam_end"],
                )
                events.append(event)
    if len(events) != site["event_count"] or len({e["id"] for e in events}) != len(events):
        raise ValueError(f"Unexpected generated event count for {site['host']}: {len(events)}")
    return events


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    pqi_audit = json.loads(PQI_AUDIT.read_text(encoding="utf-8"))
    pqi_items = {item["id"]: item for item in pqi_audit["items"]}
    summaries = []
    with sqlite3.connect(args.database, timeout=30) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        for site in SITES:
            schedule_page = pinned_page(site["schedule_raw"], site["schedule_sha256"])
            list_page = pinned_page(site["qualifications_raw"], site["qualifications_sha256"])
            names, windows = group_names_and_windows(schedule_page, site["listed_count"])
            registrations = official_registrations(list_page, site["registered_count"])
            linked, unresolved = linked_registrations(
                connection, site, names, registrations, pqi_items,
            )
            events = make_events(site, names, windows, linked)
            if args.do_import:
                with connection:
                    upsert_source(connection, {
                        "id": site["source_id"],
                        "title": f"한국심리교육협회 {site['host']} 2026년도 수강반별 시험일정",
                        "provider": ISSUER,
                        "source_url": site["schedule_url"],
                        "raw_path": site["schedule_raw"],
                        "retrieved_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
                        "source_modified_at": None,
                        "sha256": site["schedule_sha256"],
                        "rows": len(events),
                    })
                    connection.execute("DELETE FROM exam_event WHERE source_id=?",
                                       (site["source_id"],))
                    connection.executemany(INSERT_EVENT, events)
            stored = [tuple(row) for row in connection.execute(
                "SELECT id,exam_start,exam_end,exam_title FROM exam_event "
                "WHERE source_id=? ORDER BY id", (site["source_id"],)
            )]
            expected = sorted((event["id"], event["exam_start"],
                               event["exam_end"], event["exam_title"])
                              for event in events)
            stored_verified = stored == expected
            if args.do_import and not stored_verified:
                raise ValueError(f"Imported event rows differ from official snapshot: {site['host']}")
            summaries.append({
                "host": site["host"],
                "schedule_url": site["schedule_url"],
                "schedule_raw": site["schedule_raw"],
                "schedule_sha256": site["schedule_sha256"],
                "qualifications_url": site["qualifications_url"],
                "qualifications_raw": site["qualifications_raw"],
                "qualifications_sha256": site["qualifications_sha256"],
                "listed_courses": sum(map(len, names.values())),
                "exact_current_registration_matches": len(linked),
                "excluded_schedule_names_without_same_site_registration": unresolved,
                "future_or_ongoing_windows_by_duration": {str(w): len(windows[w]) for w in (4, 5, 6)},
                "linked_events": len(events),
                "stored_events_verified": stored_verified,
                "registration_numbers": {name: item["registration_number"] for name, item in linked.items()},
            })
    AUDIT.write_text(json.dumps({
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "as_of": AS_OF.isoformat(),
        "scope": "Only exact current PQI registration numbers in each site's official qualification list",
        "course_caveat": "Dates are exam windows for each course cohort. Applicants must confirm their own cohort; grades, exact sitting time, and eligibility are not published in this table.",
        "imported": all(site["stored_events_verified"] for site in summaries),
        "import_requested_in_this_run": args.do_import,
        "total_qualifications": sum(s["exact_current_registration_matches"] for s in summaries),
        "total_events": sum(s["linked_events"] for s in summaries),
        "sites": summaries,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "imported": all(site["stored_events_verified"] for site in summaries),
        "qualifications": sum(s["exact_current_registration_matches"] for s in summaries),
        "events": sum(s["linked_events"] for s in summaries),
    }))


if __name__ == "__main__":
    main()
