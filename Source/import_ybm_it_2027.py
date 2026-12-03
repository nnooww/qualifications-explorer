"""Import YBM's official 2027 COS, COS Pro and DATA regular examinations.

The three issuer pages contain twelve rounds each. COS Pro shares its calendar
across the five separately registered programming-language qualifications.
Snapshots are pinned so a later edit cannot silently change imported dates.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import unicodedata
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
AUDIT = ROOT / "audit_ybm_it_2027.json"
ISSUER = "(주)와이비엠"
SOURCES = {
    "cos": {
        "id": "ybm-cos-2027",
        "path": ROOT / "raw" / "ybm_cos_2027.html",
        "url": "https://www.ybmit.com/cos/cos_info.jsp",
        "sha256": "2e5234f54681ac801886bf3e536df75e8eed69e9d6522cc99ec676d15f4c606c",
        "title": "2027년 COS 정기시험 일정",
        "rounds": range(91, 103),
        "registrations": {"2021-002223": "COS(코딩활용능력시험)"},
        "phase": "practical",
    },
    "cos_pro": {
        "id": "ybm-cos-pro-2027",
        "path": ROOT / "raw" / "ybm_cos_pro_2027.html",
        "url": "https://www.ybmit.com/cos_pro/cos_pro_info.jsp",
        "sha256": "96e1a7345260a10daab16c54a7f5137f2ed113acc45214510be8905c1d623f87",
        "title": "2027년 COS Pro 정기시험 일정",
        "rounds": range(83, 95),
        "registrations": {
            "2018-000443": "COS Pro(코딩전문가자격시험)(Java)",
            "2018-000444": "COS Pro(코딩전문가자격시험)(C++)",
            "2018-000445": "COS Pro(코딩전문가자격시험)(C)",
            "2018-000446": "COS Pro(코딩전문가자격시험)(Python)",
            "2022-002866": "COS Pro(코딩전문가자격시험)(C#)",
        },
        "phase": "practical",
    },
    "data": {
        "id": "ybm-data-2027",
        "path": ROOT / "raw" / "ybm_data_2027.html",
        "url": "https://www.ybmit.com/data/data_info.jsp",
        "sha256": "c1354af4cb6f45ef5db0f340a6f3b7f1feac6cace48265680d606df77e388b54",
        "title": "2027년 DATA 정기시험 일정",
        "rounds": range(37, 49),
        "registrations": {"2021-003229": "DATA(데이터분석기술평가)"},
        "phase": "unspecified",
    },
}
DATE = re.compile(r"(20\d{2})\.(\d{2})\.(\d{2})\s*\(([월화수목금토일])\)")
WEEKDAYS = "월화수목금토일"


def normalized(value: str) -> str:
    return "".join(unicodedata.normalize("NFKC", value).split())


def official_page(source: dict) -> BeautifulSoup:
    raw = source["path"].read_bytes()
    if hashlib.sha256(raw).hexdigest() != source["sha256"]:
        raise ValueError(f"YBM official page snapshot changed: {source['path']}")
    soup = BeautifulSoup(raw.decode("utf-8"), "html.parser")
    text = normalized(soup.get_text(" ", strip=True))
    for number, name in source["registrations"].items():
        if number not in text or normalized(name) not in text:
            raise ValueError(f"YBM page does not identify {name} ({number})")
    return soup


def parse_date(value: str) -> date:
    match = DATE.search(value)
    if match is None:
        raise ValueError(f"YBM date not found: {value!r}")
    parsed = date(*(int(part) for part in match.groups()[:3]))
    if WEEKDAYS[parsed.weekday()] != match[4]:
        raise ValueError(f"YBM weekday contradicts date: {value!r}")
    return parsed


def official_rows(source: dict) -> list[dict]:
    soup = official_page(source)
    matches = [table for table in soup.find_all("table")
               if table.find("caption") and
               table.find("caption").get_text(" ", strip=True) == source["title"]]
    if len(matches) != 1:
        raise ValueError(f"Expected one YBM 2027 schedule table: {source['title']}")
    cells = [[cell.get_text(" ", strip=True) for cell in tr.find_all(["th", "td"])]
             for tr in matches[0].find_all("tr")]
    if cells[0] != ["회차", "시험일시", "등급", "접수기간", "성적발표"]:
        raise ValueError(f"YBM schedule header changed: {source['title']}")
    if len(cells) != 13 or len(cells[1]) != 5 or any(len(row) != 3 for row in cells[2:]):
        raise ValueError(f"YBM schedule must have twelve complete rounds: {source['title']}")
    if cells[1][4] != "시험종료 즉시":
        raise ValueError(f"YBM result timing changed: {source['title']}")
    expected_grade = ("1 ~ 4급" if source["id"] == "ybm-cos-2027"
                      else "1 ~ 3급" if source["id"] == "ybm-cos-pro-2027"
                      else "1 ~ 2급")
    if cells[1][2] != expected_grade:
        raise ValueError(f"YBM qualification grades changed: {source['title']}")
    rows = []
    for raw in cells[1:]:
        round_match = re.fullmatch(r"(\d+)\s*회", raw[0])
        if round_match is None:
            raise ValueError(f"Invalid YBM round: {raw[0]}")
        exam = parse_date(raw[1])
        period = raw[3] if len(raw) == 5 else raw[2]
        dates = DATE.findall(period)
        if len(dates) != 2 or period.count("~") != 1:
            raise ValueError(f"Invalid YBM registration period: {period}")
        registration_start, registration_end = (parse_date(part.strip()) for part in period.split("~"))
        if not registration_start <= registration_end < exam or exam.year != 2027:
            raise ValueError(f"Impossible YBM date order: {raw}")
        rows.append({
            "round": int(round_match[1]),
            "exam_date": exam.isoformat(),
            "registration_start": registration_start.isoformat(),
            "registration_end": registration_end.isoformat(),
            "exam_start_time": "14:00",
            "result_timing": "시험종료 즉시",
            "grade": expected_grade,
            "source_cells": raw,
        })
    if [row["round"] for row in rows] != list(source["rounds"]):
        raise ValueError(f"Unexpected YBM rounds: {source['title']}")
    return rows


def catalog_identities(connection: sqlite3.Connection, source: dict) -> dict[str, dict]:
    connection.row_factory = sqlite3.Row
    identities = {}
    for number, name in source["registrations"].items():
        matches = connection.execute(
            "SELECT id,name,managing_body,status,registration_number,family "
            "FROM qualification WHERE registration_number=?", (number,),
        ).fetchall()
        if len(matches) != 1:
            raise ValueError(f"YBM registration number must be unique: {number}")
        identity = dict(matches[0])
        if (identity["id"] != f"P:{number}" or identity["family"] != "private" or
                identity["status"] != "등록완료" or identity["managing_body"] != ISSUER or
                normalized(identity["name"]) != normalized(name)):
            raise ValueError(f"YBM PQI identity changed: {identity}")
        identities[number] = identity
    return identities


def build_events(source: dict, rows: list[dict], identities: dict[str, dict]) -> list[dict]:
    events = []
    for number, identity in identities.items():
        for row in rows:
            event = empty_event(
                f"{source['id']}:{number}:{row['round']}", source["id"],
                len(events) + 1, identity["name"], {"registration_number": number, **row},
            )
            event.update(
                source_record_id=f"{number}:round:{row['round']}",
                source_record_url=source["url"],
                qualification_id=identity["id"],
                qualification_type="등록민간자격",
                exam_title=f"2027년 {source['title'].removeprefix('2027년 ')}",
                exam_kind="정기시험",
                round_label=f"제{row['round']}회",
                phase=source["phase"],
                phase_raw="실기" if source["phase"] == "practical" else "시험",
                schedule_year="2027",
                schedule_year_basis="official_issuer_schedule",
                registration_start=row["registration_start"],
                registration_end=row["registration_end"],
                online_registration_raw=f"{row['registration_start']} ~ {row['registration_end']}",
                online_registration_start=row["registration_start"],
                online_registration_end=row["registration_end"],
                exam_date_raw=f"{row['exam_date']} 14:00",
                exam_start=row["exam_date"],
                exam_end=row["exam_date"],
                exam_start_time=row["exam_start_time"],
                result_date=row["exam_date"],
            )
            events.append(event)
    return events


def import_events(connection: sqlite3.Connection, source: dict, events: list[dict]) -> None:
    retrieved_at = datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds")
    record = {
        "id": source["id"], "title": source["title"], "provider": "(주)와이비엠",
        "source_url": source["url"],
        "raw_path": str(source["path"].relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": retrieved_at,
        "source_modified_at": "2026-11-19",
        "sha256": source["sha256"], "rows": len(events),
    }
    connection.execute("PRAGMA foreign_keys = ON")
    with connection:
        upsert_source(connection, record)
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (source["id"],))
        connection.executemany(INSERT_EVENT, events)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    audit = {"issuer": ISSUER, "source_modified_at": "2026-11-19", "sources": {}}
    with sqlite3.connect(args.database, timeout=30) as connection:
        for key, source in SOURCES.items():
            rows = official_rows(source)
            identities = catalog_identities(connection, source)
            events = build_events(source, rows, identities)
            if args.do_import:
                import_events(connection, source, events)
            audit["sources"][key] = {
                "source_url": source["url"], "sha256": source["sha256"],
                "qualifications": list(identities), "rounds": len(rows),
                "events": len(events), "first_exam": rows[0]["exam_date"],
                "last_exam": rows[-1]["exam_date"],
            }
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import,
                      "qualifications": sum(len(x["qualifications"]) for x in audit["sources"].values()),
                      "events": sum(x["events"] for x in audit["sources"].values())}))


if __name__ == "__main__":
    main()
