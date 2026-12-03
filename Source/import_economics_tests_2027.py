"""Audit/import official 2027 TESAT and Maeil Business Newspaper exam schedules.

The three issuer-owned HTML snapshots are pinned by SHA256. This importer only
links events to active PQI registrations after number, name, and issuer checks.
The MK schedule labels registration and result dates as planned; that caveat is
retained in every event's source payload and exam title.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import date
from pathlib import Path

from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
AUDIT = ROOT / "audit_economics_tests_2027.json"
SOURCES = {
    "tesat-general-2027": {
        "path": ROOT / "raw" / "tesat_2027_general.html",
        "url": "https://www.tesat.or.kr/app.frm.general.exam/schedule.regular",
        "sha256": "4ba2b6d3c50906cffd7a18ab9b4642e85b6faaee83c68e20a05b90159aafd0be",
        "title": "2027년 TESAT 정기시험 일정",
        "provider": "한국경제신문",
        "modified": "2026-10-16",
        "registration_number": "2009-0008",
        "name": "경제이해력검증시험TESAT",
        "issuer": "한국경제신문",
    },
    "tesat-junior-2027": {
        "path": ROOT / "raw" / "tesat_2027_junior.html",
        "url": "https://www.tesat.or.kr/app.frm.junior.exam/schedule.regular",
        "sha256": "af36dd638c800876fb097ca7a111d413a450e460b6b9138c005dae154f4b9dc1",
        "title": "2027년 주니어 TESAT 정기시험 일정",
        "provider": "한국경제신문",
        "modified": "2026-10-16",
        "registration_number": "2012-0732",
        "name": "청소년경제이해력검증시험 주니어 TESAT(테샛)",
        "issuer": "한국경제신문",
    },
    "maekyung-2027": {
        "path": ROOT / "raw" / "mk_test_2027.html",
        "url": "https://exam.mk.co.kr/online_main.php?MM=2%3A",
        "sha256": "288706954e212769304695088c8bac8af0b37b6292a7e1be96ea4c7cbbc4c60b",
        "title": "2027년도 매경TEST 및 틴매경TEST 시험일정",
        "provider": "매일경제신문사",
        "modified": "2026-10-19",
    },
}
MK_QUALIFICATIONS = {
    "2009-0342": ("매경TEST", "매일경제신문사"),
    "2012-0277": ("경제·금융이해력인증시험틴매경TEST", "매일경제신문사"),
}
KOREAN_DATE = re.compile(r"(20\d{2})년\s*(\d{1,2})월\s*(\d{1,2})일")
DOTTED_DATE = re.compile(r"(20\d{2})\.(\d{1,2})\.(\d{1,2})")


def iso(match: re.Match) -> str:
    return date(*(int(part) for part in match.groups())).isoformat()


def pinned_html(source: dict) -> BeautifulSoup:
    raw = source["path"].read_bytes()
    if hashlib.sha256(raw).hexdigest() != source["sha256"]:
        raise ValueError(f"Official schedule snapshot changed: {source['path']}")
    encoding = "euc-kr" if "tesat.or.kr" in source["url"] else "utf-8"
    return BeautifulSoup(raw.decode(encoding), "html.parser")


def table_cells(table) -> list[list[str]]:
    return [[cell.get_text(" ", strip=True) for cell in tr.find_all(["th", "td"])]
            for tr in table.find_all("tr")]


def tesat_rows(source_id: str, source: dict) -> list[dict]:
    tables = pinned_html(source).find_all("table")
    if len(tables) != 1:
        raise ValueError(f"Expected one official TESAT schedule table: {source_id}")
    rows = []
    for cells in table_cells(tables[0])[1:]:
        if len(cells) != 4 or not cells[0].isdigit():
            raise ValueError(f"Unexpected TESAT schedule row: {cells}")
        exam = KOREAN_DATE.findall(cells[1])
        registration = KOREAN_DATE.findall(cells[2])
        result = KOREAN_DATE.findall(cells[3])
        if len(exam) != 1 or len(registration) != 2 or len(result) != 1:
            raise ValueError(f"Incomplete TESAT dates: {cells}")
        values = [date(*(int(part) for part in value)).isoformat()
                  for value in (registration[0], registration[1], exam[0], result[0])]
        if values[2][:4] != "2027":
            continue
        if not (values[0] <= values[1] < values[2] < values[3]):
            raise ValueError(f"Impossible TESAT dates: {cells}")
        rows.append({"source_id": source_id, "round": int(cells[0]),
                     "registration_number": source["registration_number"],
                     "registration_start": values[0], "registration_end": values[1],
                     "exam_date": values[2], "result_date": values[3],
                     "cells": cells, "tentative_registration_and_result": False})
    expected_rounds = (set(range(111, 119)) if source_id == "tesat-general-2027"
                       else {47, 48, 49})
    if {row["round"] for row in rows} != expected_rounds:
        raise ValueError(f"TESAT 2027 rounds changed: {source_id}")
    return rows


def mk_rows(source: dict) -> list[dict]:
    tables = pinned_html(source).find_all("table")
    matches = [table for table in tables if "틴매경TEST" in table.get_text(" ", strip=True)
               and "119회" in table.get_text(" ", strip=True)]
    if len(matches) != 2:
        # The outer page layout table contains the inner exam table.
        raise ValueError(f"Expected outer and inner MK schedule tables, got {len(matches)}")
    table = min(matches, key=lambda item: len(item.get_text(" ", strip=True)))
    rows = []
    for cells in table_cells(table)[1:]:
        if len(cells) != 6:
            raise ValueError(f"Unexpected MK schedule row: {cells}")
        round_match = re.fullmatch(r"(\d+)회", cells[0])
        if not round_match:
            raise ValueError(f"Missing MK round: {cells}")
        exam = DOTTED_DATE.findall(cells[2])
        registration = DOTTED_DATE.findall(cells[3])
        result = DOTTED_DATE.findall(cells[5])
        if len(exam) != 1 or len(registration) != 2 or len(result) != 1:
            raise ValueError(f"Incomplete MK dates: {cells}")
        dates = [date(*(int(part) for part in value)).isoformat()
                 for value in (registration[0], registration[1], exam[0], result[0])]
        if not (dates[0] <= dates[1] < dates[2] < dates[3]):
            raise ValueError(f"Impossible MK dates: {cells}")
        rows.append({"source_id": "maekyung-2027", "round": int(round_match[1]),
                     "registration_number": "2009-0342", "registration_start": dates[0],
                     "registration_end": dates[1], "exam_date": dates[2],
                     "result_date": dates[3], "cells": cells,
                     "tentative_registration_and_result": True})
        teen_match = re.fullmatch(r"(\d+)회", cells[1])
        if teen_match:
            teen = dict(rows[-1], round=int(teen_match[1]), registration_number="2012-0277")
            rows.append(teen)
        elif cells[1] != "-":
            raise ValueError(f"Unexpected teen MK round: {cells}")
    if ({row["round"] for row in rows if row["registration_number"] == "2009-0342"}
            != set(range(119, 127)) or
            {row["round"] for row in rows if row["registration_number"] == "2012-0277"}
            != {56, 57, 58}):
        raise ValueError("MK 2027 rounds changed")
    return rows


def catalog_identities(connection: sqlite3.Connection) -> dict[str, dict]:
    connection.row_factory = sqlite3.Row
    expected = {source["registration_number"]: (source["name"], source["issuer"])
                for source in SOURCES.values() if "registration_number" in source}
    expected.update(MK_QUALIFICATIONS)
    identities = {}
    for number, (name, issuer) in expected.items():
        rows = connection.execute(
            "SELECT id,name,managing_body,status,registration_number FROM qualification "
            "WHERE family='private' AND registration_number=?", (number,),
        ).fetchall()
        if len(rows) != 1:
            raise ValueError(f"PQI registration {number}: expected one active record")
        row = dict(rows[0])
        if (row["id"] != f"P:{number}" or row["name"] != name
                or row["managing_body"] != issuer or row["status"] != "등록완료"):
            raise ValueError(f"PQI registration {number} no longer matches issuer: {row}")
        identities[number] = row
    return identities


def build_events(rows: list[dict], identities: dict[str, dict]) -> dict[str, list[dict]]:
    grouped = {source_id: [] for source_id in SOURCES}
    for row in rows:
        source_id = row["source_id"]
        number = row["registration_number"]
        identity = identities[number]
        event = empty_event(
            f"{source_id}:{number}:{row['round']}", source_id,
            len(grouped[source_id]) + 1, identity["name"], row,
        )
        tentative = row["tentative_registration_and_result"]
        event.update(
            source_record_id=f"round:{row['round']}",
            source_record_url=SOURCES[source_id]["url"],
            qualification_id=identity["id"],
            qualification_type="민간자격",
            exam_title=("2027년 매경TEST 정기시험(접수 및 성적발표 예정)"
                        if tentative else "2027년 TESAT 정기시험"),
            exam_kind="정기시험",
            round_label=f"제{row['round']}회",
            phase="unspecified",
            phase_raw="시험",
            schedule_year="2027",
            schedule_year_basis="official_announcement",
            registration_start=row["registration_start"],
            registration_end=row["registration_end"],
            online_registration_raw=row["cells"][3 if tentative else 2],
            online_registration_start=row["registration_start"],
            online_registration_end=row["registration_end"],
            exam_date_raw=row["cells"][2 if tentative else 1],
            exam_start=row["exam_date"],
            exam_end=row["exam_date"],
            exam_start_time="10:00" if tentative else None,
            result_date=row["result_date"],
        )
        grouped[source_id].append(event)
    if {key: len(value) for key, value in grouped.items()} != {
        "tesat-general-2027": 8, "tesat-junior-2027": 3, "maekyung-2027": 11,
    }:
        raise ValueError("Expected 22 TESAT/MK qualification-specific events")
    return grouped


def import_events(connection: sqlite3.Connection, grouped: dict[str, list[dict]]) -> None:
    connection.execute("PRAGMA foreign_keys = ON")
    with connection:
        for source_id, events in grouped.items():
            source = SOURCES[source_id]
            source_row = {
                "id": source_id, "title": source["title"], "provider": source["provider"],
                "source_url": source["url"],
                "raw_path": str(source["path"].relative_to(ROOT)).replace("\\", "/"),
                "retrieved_at_kst": "2026-11-24T22:30:00+09:00",
                "source_modified_at": source["modified"],
                "sha256": source["sha256"],
                "rows": len(events),
            }
            upsert_source(connection, source_row)
            connection.execute("DELETE FROM exam_event WHERE source_id=?", (source_id,))
            connection.executemany(INSERT_EVENT, events)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    rows = []
    for source_id in ("tesat-general-2027", "tesat-junior-2027"):
        rows.extend(tesat_rows(source_id, SOURCES[source_id]))
    rows.extend(mk_rows(SOURCES["maekyung-2027"]))
    with sqlite3.connect(args.database, timeout=30) as connection:
        identities = catalog_identities(connection)
        grouped = build_events(rows, identities)
        if args.do_import:
            import_events(connection, grouped)
    audit = {"sources": {source_id: {"url": source["url"], "sha256": source["sha256"]}
                         for source_id, source in SOURCES.items()},
             "events": [{key: event[key] for key in (
                 "source_id", "qualification_id", "qualification_name", "round_label",
                 "registration_start", "registration_end", "exam_start", "result_date",
             )} for events in grouped.values() for event in events]}
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import,
                      "events_by_source": {key: len(value) for key, value in grouped.items()}},
                     ensure_ascii=True))


if __name__ == "__main__":
    main()
