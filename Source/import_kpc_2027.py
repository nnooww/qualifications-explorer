"""Audit and optionally import the KPC-issued 2027 private qualification exam plan.

The six-page 2026-10-01 KPC PDF announces 2027 exam dates for 15 registered
qualifications. A schedule row is assigned only after registration number,
exact qualification name, issuer, and current registration status all match.

Run `python import_kpc_2027.py` to generate a reviewable JSON audit. After the
PQI registry has been refreshed and the audit reviewed, run with `--import`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from collections import Counter
from datetime import date
from pathlib import Path

import fitz

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
PDF = ROOT / "raw" / "kpc_exam_schedule_2027.pdf"
AUDIT = ROOT / "audit_kpc_2027.json"
SOURCE_ID = "kpc-private-2027-pdf"
SOURCE_URL = (
    "https://license.kpc.or.kr/nasec/download.do?"
    "filename=schedule%5CKPC_exam_schedule_2027.pdf"
)
SOURCE_PAGE = "https://license.kpc.or.kr/nasec/rceptexmncnfirm/selectExprschdul.do?year=2027"
EXPECTED_SHA256 = "cb5b8a10de6a4a6b86a4df62612c06101d9b87f1b5f657047d234851bdbcc6e6"
EXPECTED_TABLE_ROWS = (16, 12, 4, 6, 6, 8, 4, 6, 4, 12, 6)
DATE_PART = re.compile(r"(?<!\d)(?:(2[678])\.)?(\d{1,2})\.(\d{1,2})(?!\d)")
ROUND = re.compile(r"제(\d+)회")

# (PDF page number, zero-based table number): (label, PQI registration numbers)
TABLES = {
    (1, 0): ("ITQ", ("2008-0191",)),
    (1, 1): ("ITQ", ("2008-0191",)),
    (2, 0): ("GTQ/GTQi", ("2008-0192", "2012-0697")),
    (3, 0): ("GTQid", ("2014-5715",)),
    (3, 1): ("GTQ-AI", ("2025-007004",)),
    (4, 0): ("ERP정보관리사", ("2008-0193", "2008-0194", "2008-0195", "2008-0196")),
    (4, 1): ("SMAT", ("2013-0384",)),
    (5, 0): ("DEQ", ("2011-0461",)),
    (5, 1): ("AI-POT", ("2024-002196",)),
    (5, 2): ("AIBT", ("2025-006210",)),
    (6, 0): ("CAD실무능력평가", ("2018-005136",)),
    (6, 1): ("SW코딩자격", ("2017-002743",)),
}

EXPECTED_NAMES = {
    "2008-0191": "정보기술자격(ITQ)",
    "2008-0192": "GTQ(그래픽기술자격)",
    "2012-0697": "GTQi(그래픽기술자격 일러스트)",
    "2014-5715": "GTQid(그래픽기술자격인디자인)",
    "2025-007004": "GTQ-AI(그래픽기술자격-AI)",
    "2008-0193": "ERP회계정보관리사",
    "2008-0194": "ERP인사정보관리사",
    "2008-0195": "ERP생산정보관리사",
    "2008-0196": "ERP물류정보관리사",
    "2013-0384": "SMAT(서비스경영자격)",
    "2011-0461": "DEQ(디지털윤리자격)",
    "2024-002196": "AI-POT(AI프롬프트활용능력)",
    "2025-006210": "AIBT(AI비즈니스활용능력)",
    "2018-005136": "CAD실무능력평가(CAT)",
    "2017-002743": "SW코딩자격",
}
HELD_REGISTRATIONS = {"2025-006210", "2025-007004"}  # AIBT and GTQ-AI lack distinct-holder proof.


def first_date(raw: str, default_year: int = 2027) -> str:
    match = DATE_PART.search(raw or "")
    if not match:
        raise ValueError(f"No date in KPC PDF cell: {raw!r}")
    year = 2000 + int(match[1]) if match[1] else default_year
    return date(year, int(match[2]), int(match[3])).isoformat()


def registration_range(raw: str) -> tuple[str, str]:
    matches = list(DATE_PART.finditer(raw or ""))
    if len(matches) != 2:
        raise ValueError(f"Expected two registration dates in KPC PDF cell: {raw!r}")
    start = first_date(matches[0].group(), 2027)
    end = first_date(matches[1].group(), int(start[:4]))
    if end < start:
        raise ValueError(f"Registration period runs backward: {raw!r}")
    return start, end


def pdf_tables() -> list[dict]:
    if hashlib.sha256(PDF.read_bytes()).hexdigest() != EXPECTED_SHA256:
        raise ValueError("The KPC PDF changed; review the new official document before importing")
    document = fitz.open(PDF)
    if len(document) != 6:
        raise ValueError(f"Expected six KPC PDF pages, got {len(document)}")

    records = []
    for page_number, page in enumerate(document, start=1):
        tables = page.find_tables().tables
        expected = sum(1 for key in TABLES if key[0] == page_number)
        if len(tables) != expected:
            raise ValueError(f"Page {page_number}: expected {expected} tables, found {len(tables)}")
        for table_number, table in enumerate(tables):
            label, registration_numbers = TABLES[(page_number, table_number)]
            for source_row_in_table, cells in enumerate(table.extract(), start=1):
                if cells[0] == "회차":
                    continue
                round_match = ROUND.search(cells[0] or "")
                if not round_match or len(cells) != 6:
                    raise ValueError(f"Malformed KPC PDF row on page {page_number}: {cells}")
                exam_date = first_date(cells[4])
                online_start, online_end = registration_range(cells[1])
                if not (online_start <= online_end <= exam_date):
                    raise ValueError(f"Impossible KPC PDF dates on page {page_number}: {cells}")
                result_date = first_date(cells[5])
                if result_date < exam_date:
                    raise ValueError(f"Result before exam on page {page_number}: {cells}")
                records.append({
                    "page": page_number,
                    "table": table_number + 1,
                    "row": source_row_in_table,
                    "label": label,
                    "registration_numbers": registration_numbers,
                    "round": int(round_match[1]),
                    "special": "특별" in cells[0],
                    "cells": cells,
                    "online_start": online_start,
                    "online_end": online_end,
                    "in_person_date": first_date(cells[2], int(online_start[:4])),
                    "admission_ticket_date": first_date(cells[3], 2027),
                    "exam_date": exam_date,
                    "result_date": result_date,
                })
    if len(records) != sum(EXPECTED_TABLE_ROWS):
        raise ValueError(f"Expected {sum(EXPECTED_TABLE_ROWS)} KPC PDF schedule rows, got {len(records)}")
    if tuple(len([r for r in records if r["label"] == label]) for label in (
        "ITQ", "GTQ/GTQi", "GTQid", "GTQ-AI", "ERP정보관리사", "SMAT",
        "DEQ", "AI-POT", "AIBT", "CAD실무능력평가", "SW코딩자격",
    )) != EXPECTED_TABLE_ROWS:
        raise ValueError("KPC PDF table row counts changed")
    return records


def catalog_matches(connection: sqlite3.Connection) -> dict[str, dict]:
    connection.row_factory = sqlite3.Row
    matches = {}
    for number, name in EXPECTED_NAMES.items():
        rows = connection.execute(
            "SELECT id, name, managing_body, status, registration_number "
            "FROM qualification WHERE family='private' AND registration_number=?",
            (number,),
        ).fetchall()
        if len(rows) != 1:
            raise ValueError(f"PQI registration {number}: expected one catalog record, got {len(rows)}")
        record = dict(rows[0])
        if (record["id"] != f"P:{number}" or record["name"] != name
                or "한국생산성본부" not in (record["managing_body"] or "")
                or record["status"] != "등록완료"):
            raise ValueError(f"PQI registration {number} no longer matches reviewed KPC identity: {record}")
        matches[number] = record
    return matches


def build_events(records: list[dict], matches: dict[str, dict]) -> list[dict]:
    events = []
    for source_row, record in enumerate(records, start=1):
        for number in record["registration_numbers"]:
            if number in HELD_REGISTRATIONS:
                continue
            qualification = matches[number]
            raw = {key: value for key, value in record.items() if key not in (
                "registration_numbers", "online_start", "online_end", "in_person_date",
                "admission_ticket_date", "exam_date", "result_date",
            )}
            raw["registration_number"] = number
            event = empty_event(
                f"{SOURCE_ID}:{number}:{record['page']}:{record['table']}:{record['round']}",
                SOURCE_ID, source_row, qualification["name"], raw,
            )
            kind = "특별시험" if record["special"] else "정기시험"
            event.update(
                source_record_id=f"pdf:p{record['page']}:t{record['table']}:r{record['row']}",
                source_record_url=SOURCE_URL,
                qualification_id=qualification["id"],
                qualification_type="민간자격",
                exam_title=f"2027년 KPC {record['label']} {kind}",
                exam_kind=kind,
                round_label=f"제{record['round']}회" + (" 특별" if record["special"] else ""),
                phase="unspecified",
                phase_raw="시험",
                schedule_year="2027",
                schedule_year_basis="official_announcement",
                registration_start=record["online_start"],
                registration_end=record["online_end"],
                online_registration_raw=record["cells"][1],
                online_registration_start=record["online_start"],
                online_registration_end=record["online_end"],
                in_person_registration_raw=record["cells"][2],
                in_person_registration_start=record["in_person_date"],
                in_person_registration_end=record["in_person_date"],
                admission_ticket_available_on=record["admission_ticket_date"],
                exam_date_raw=record["cells"][4],
                exam_start=record["exam_date"],
                exam_end=record["exam_date"],
                result_date=record["result_date"],
            )
            events.append(event)
    if len(events) != 104 or len({e["id"] for e in events}) != 104:
        raise ValueError("Expected 104 unique threshold-eligible KPC events")
    return events


def import_events(connection: sqlite3.Connection, events: list[dict], raw_row_count: int) -> None:
    if any(event["qualification_id"].removeprefix("P:") in HELD_REGISTRATIONS
           for event in events):
        raise ValueError("KPC AI import held until distinct-acquirer threshold is verified")
    source = {
        "id": SOURCE_ID,
        "title": "2027년 KPC 자격시험 일정 안내",
        "provider": "한국생산성본부",
        "source_url": SOURCE_PAGE,
        "raw_path": str(PDF.relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": "2026-11-24T21:35:00+09:00",
        "source_modified_at": "2026-10-01",
        "sha256": EXPECTED_SHA256,
        "rows": raw_row_count,
    }
    connection.execute("PRAGMA foreign_keys = ON")
    with connection:
        upsert_source(connection, source)
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, events)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()

    records = pdf_tables()
    with sqlite3.connect(args.database, timeout=30) as connection:
        matches = catalog_matches(connection)
        events = build_events(records, matches)
        if args.do_import:
            import_events(connection, events, len(records))

    audit = {
        "source_url": SOURCE_URL,
        "source_page": SOURCE_PAGE,
        "source_sha256": EXPECTED_SHA256,
        "announcement_date": "2026-10-01",
        "raw_schedule_rows": len(records),
        "qualification_count": len(matches),
        "event_count": len(events),
        "events_by_qualification": dict(sorted(Counter(
            e["qualification_name"] for e in events).items())),
        "events": [{key: event[key] for key in (
            "id", "source_record_id", "qualification_id", "qualification_name",
            "round_label", "exam_kind", "registration_start", "registration_end",
            "admission_ticket_available_on", "exam_start", "result_date",
        )} for event in events],
    }
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "qualifications": len(matches),
                      "source_rows": len(records), "events": len(events)}, ensure_ascii=True))


if __name__ == "__main__":
    main()
