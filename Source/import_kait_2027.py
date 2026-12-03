"""Import verified 2027 KAIT exam dates from its official two-page PDF.

The PDF is attached to notice 6144. Notice 6143 confirms that KAIT's
검색광고마케터 becomes AI광고마케팅전문가 in 2027; the same issuer has one active
PQI registration under the previous name. ICQA dates are unrelated.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from collections import Counter
from datetime import date, datetime
from pathlib import Path

import fitz

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
PDF = ROOT / "raw" / "kait_exam_schedule_2027.pdf"
AUDIT = ROOT / "audit_kait_2027.json"
SOURCE_ID = "kait-2027-official-pdf"
SOURCE_URL = "https://ihd.or.kr/noticeview.do?board_no=6144"
EXPECTED_SHA256 = "bd18f7a4357d21095f03547f8b999f1d46112f4851837555f6e3c26793e65193"
ISSUER = "사단법인 한국정보통신진흥협회"
EXPECTED = {
    "P:2008-0265": ("디지털정보활용능력(DIAT)", "2008-0265", 14),
    "P:2008-0268": ("리눅스마스터", "2008-0268", 12),
    "P:2024-001939": ("코딩활용능력", "2024-001939", 12),
    "P:2022-001160": ("SNS광고마케터", "2022-001160", 4),
    "P:2024-003054": ("AI활용능력/프롬프트엔지니어", "2024-003054", 3),
    "P:2012-1136": ("검색광고마케터", "2012-1136", 8),
}
TABLE_MAP = {
    (0, 0): "P:2008-0265",
    (0, 1): "P:2008-0268",
    (1, 0): None,  # This table has several qualifications.
}
DATE_TOKEN = re.compile(r"(?:(\d{2})\.)?(\d{1,2})\.(\d{1,2})\.\(([월화수목금토일])\)")
WEEKDAYS = "월화수목금토일"


def parse_date(value: str, *, default_year: int = 2027) -> date:
    normalized = value.replace("’", "").replace("‘", "").replace("'", "").strip()
    match = DATE_TOKEN.fullmatch(normalized)
    if match is None:
        raise ValueError(f"Unexpected KAIT date: {value!r}")
    year = 2000 + int(match[1]) if match[1] else default_year
    parsed = date(year, int(match[2]), int(match[3]))
    if WEEKDAYS[parsed.weekday()] != match[4]:
        raise ValueError(f"KAIT PDF weekday mismatch: {value!r}")
    return parsed


def parse_period(value: str) -> tuple[str, str]:
    pieces = value.split("~")
    if len(pieces) != 2:
        raise ValueError(f"Unexpected KAIT registration period: {value!r}")
    first = parse_date(pieces[0])
    second_normalized = pieces[1].strip().replace("’", "").replace("‘", "").replace("'", "")
    second_match = DATE_TOKEN.fullmatch(second_normalized)
    if second_match is None:
        raise ValueError(f"Unexpected KAIT registration period end: {value!r}")
    second_year = first.year + (1 if int(second_match[2]) < first.month else 0)
    last = parse_date(pieces[1], default_year=second_year)
    if not first <= last:
        raise ValueError(f"KAIT registration period reversed: {value!r}")
    return first.isoformat(), last.isoformat()


def official_rows() -> tuple[list[dict], list[dict]]:
    if hashlib.sha256(PDF.read_bytes()).hexdigest() != EXPECTED_SHA256:
        raise ValueError("KAIT PDF hash changed; review official schedule before importing")
    document = fitz.open(PDF)
    if len(document) != 2 or "2027년 KAIT 자격검정 운영일정" not in document[0].get_text():
        raise ValueError("Unexpected KAIT PDF layout")
    rows: list[dict] = []
    excluded: list[dict] = []
    counts: Counter[str] = Counter()
    for page_index, page in enumerate(document):
        tables = page.find_tables().tables
        if len(tables) != (2 if page_index == 0 else 1):
            raise ValueError("KAIT PDF table count changed")
        for table_index, table in enumerate(tables):
            extracted = table.extract()
            for table_row, cells in enumerate(extracted[1:], start=2):
                if page_index == 0:
                    qid = TABLE_MAP[(page_index, table_index)]
                    grade = cells[1]
                    round_raw = cells[2]
                    stage = cells[3] if table_index == 1 else None
                    registration_raw, exam_raw, result_raw = cells[-3:]
                else:
                    if table_row <= 13:
                        qid = "P:2024-001939"
                    elif table_row <= 21:
                        qid = "P:2012-1136"
                    elif table_row <= 25:
                        qid = "P:2022-001160"
                    else:
                        qid = "P:2024-003054"
                    grade, round_raw, stage = cells[1], cells[2], cells[3]
                    registration_raw, exam_raw, result_raw = cells[-3:]
                row = {
                    "page": page_index + 1,
                    "table": table_index + 1,
                    "table_row": table_row,
                    "pdf_cells": cells,
                    "qualification_id": qid,
                    "grade": grade,
                    "round": round_raw,
                    "stage": stage,
                    "registration_raw": registration_raw,
                    "exam_raw": exam_raw,
                    "result_raw": result_raw,
                }
                counts[qid] += 1
                rows.append(row)
    for qid, (_, _, count) in EXPECTED.items():
        if counts[qid] != count:
            raise ValueError(f"KAIT PDF {qid} expected {count} rows, got {counts[qid]}")
    if len(excluded) != 0 or len(rows) != 53:
        raise ValueError("KAIT PDF row count changed")
    return rows, excluded


def catalog_identities(connection: sqlite3.Connection) -> dict[str, dict]:
    connection.row_factory = sqlite3.Row
    identities = {}
    for qid, (name, registration, _) in EXPECTED.items():
        row = connection.execute(
            "SELECT id,name,registration_number,managing_body,status,family "
            "FROM qualification WHERE id=?", (qid,),
        ).fetchone()
        if row is None:
            raise ValueError(f"KAIT PQI record missing: {qid}")
        identity = dict(row)
        if identity != {
            "id": qid, "name": name, "registration_number": registration,
            "managing_body": ISSUER, "status": "등록완료", "family": "private",
        }:
            raise ValueError(f"KAIT PQI identity changed: {identity}")
        identities[qid] = identity
    return identities


def build_events(rows: list[dict], identities: dict[str, dict]) -> list[dict]:
    events = []
    current_grade: dict[str, str] = {}
    current_round: dict[str, str] = {}
    for index, raw in enumerate(rows, start=1):
        qid = raw["qualification_id"]
        if raw["grade"]:
            current_grade[qid] = raw["grade"].replace("\n", "")
        if raw["round"]:
            current_round[qid] = raw["round"]
        grade = current_grade[qid]
        round_label = current_round[qid]
        start, end = parse_period(raw["registration_raw"])
        exam = parse_date(raw["exam_raw"]).isoformat()
        result = parse_date(raw["result_raw"]).isoformat()
        if not (start <= end < exam < result):
            raise ValueError(f"Impossible KAIT date order: {raw}")
        official_name = "AI광고마케팅전문가" if qid == "P:2012-1136" else identities[qid]["name"]
        event = empty_event(f"{SOURCE_ID}:{raw['page']}:{raw['table']}:{raw['table_row']}",
                            SOURCE_ID, index, official_name, raw)
        event.update(
            source_record_id=f"pdf:p{raw['page']}:t{raw['table']}:r{raw['table_row']}",
            source_record_url=SOURCE_URL,
            qualification_id=qid,
            qualification_type="공인민간자격" if qid in ("P:2008-0265", "P:2008-0268") else "등록민간자격",
            exam_title=f"2027년 {official_name} {grade}",
            exam_kind="정기시험",
            round_label=round_label,
            phase="unspecified",
            phase_raw=raw["stage"] or "시험",
            schedule_year="2027",
            schedule_year_basis="issuer_official_2027_pdf",
            registration_start=start,
            registration_end=end,
            online_registration_raw=raw["registration_raw"],
            online_registration_start=start,
            online_registration_end=end,
            exam_date_raw=raw["exam_raw"],
            exam_start=exam,
            exam_end=exam,
            result_date=result,
        )
        events.append(event)
    return events


def import_events(connection: sqlite3.Connection, events: list[dict]) -> None:
    source = {
        "id": SOURCE_ID,
        "title": "2027년 KAIT 자격검정 운영일정 안내",
        "provider": "한국정보통신진흥협회",
        "source_url": SOURCE_URL,
        "raw_path": str(PDF.relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_modified_at": "2026-11-02",
        "sha256": EXPECTED_SHA256,
        "rows": len(events),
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
    rows, excluded = official_rows()
    with sqlite3.connect(args.database, timeout=30) as connection:
        identities = catalog_identities(connection)
        events = build_events(rows, identities)
        if args.do_import:
            import_events(connection, events)
    audit = {
        "source_url": SOURCE_URL, "source_sha256": EXPECTED_SHA256,
        "source_notice_date": "2026-11-02", "source_pages": 2,
        "events": [
            {key: event[key] for key in (
                "id", "qualification_id", "qualification_name", "exam_title",
                "round_label", "phase_raw", "registration_start", "registration_end",
                "exam_start", "result_date",
            )} for event in events
        ],
        "excluded_unverified_rename": excluded,
    }
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "source_id": SOURCE_ID,
                      "events": len(events), "qualifications": len(identities),
                      "excluded_rename_rows": len(excluded)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
