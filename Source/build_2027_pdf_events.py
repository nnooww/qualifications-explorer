"""Audit and optionally import the MOEL 2027 regular 기능사 schedule.

The official 81-page PDF has a grade-wide date table (PDF page 9) and a
separate subject/round table (PDF pages 21-24).  A date belongs to a subject
only when both tables explicitly agree on its round.  The parser is pinned to
the reviewed PDF digest because it uses page geometry; a revised PDF requires
a fresh review.  It does not assign dates to 상시 or 미시행 entries, or to the
separate school-only written-exemption sitting.

Usage:
    python build_2027_pdf_events.py
    python build_2027_pdf_events.py --import   # only after reviewing the audit

The default command only writes audit_2027_pdf_events.json.  The optional
import replaces this source's events in one transaction and is idempotent.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import unicodedata
from collections import Counter
from datetime import date
from pathlib import Path

import fitz

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
PDF = ROOT / "raw" / "2027_national_technical_exam_plan_full.pdf"
MANIFEST = ROOT / "document_manifest.json"
DB = ROOT / "catalog.sqlite3"
AUDIT = ROOT / "audit_2027_pdf_events.json"
SOURCE_ID = "moel-2027-national-technical-plan"
EXPECTED_SHA256 = "3df76662e21b720feca3d73f446e927b4143f276b611b3c7263dc11b03915aa0"
SOURCE_PAGE = "https://www.moel.go.kr/news/notice/noticeView.do?bbs_seq=20261100752"

# Reviewed PDF geometry. Page indices are zero-based, all coordinates are PDF
# points. A per-page name boundary matters because the table's columns shift.
FUNCTIONARY_TABLES = (
    (20, 352, (124.9, 196.5, 223.0, 263.6), (367.6, 442.1, 465.7, 509.2)),
    (21, 72, (124.9, 196.5, 223.0, 263.6), (367.6, 442.1, 465.7, 509.2)),
    (22, 72, (124.9, 199.3, 225.7, 266.4), (367.6, 447.7, 471.3, 512.0)),
    (23, 72, (124.9, 196.5, 223.0, 263.6), (367.6, 442.1, 465.7, 509.2)),
)
DATE_COLUMNS = (
    (65.8, 110.8),   # round
    (111.3, 164.0),  # written registration
    (164.5, 254.0),  # written exam
    (254.5, 313.0),  # written result
    (313.5, 366.0),  # practical registration
    (366.5, 462.0),  # practical exam
    (462.3, 529.0),  # practical results (first/second announcement)
)
# The third source table row is a separate written-exemption sitting, excluded
# from ordinary qualification search; these four row boxes are regular rounds.
REGULAR_FUNCTIONARY_ROWS = (
    (134.7, 164.5),
    (164.9, 209.3),
    (247.8, 277.8),
    (278.2, 308.1),
)
DATE_RE = re.compile(r"(?<!\d)(\d{1,2})\s*[.\s]\s*(\d{1,2})\s*\.?\s*\(([월화수목금토일])\)")
WEEKDAY = "월화수목금토일"
ROUND_RE = re.compile(r"^[1-4](?:[·‧⋅∙][1-4])*$")

# The reviewed 2027 MOEL table abbreviates or rearranges these official
# qualification names. Resolve each variant to the current catalog record.
PDF_FUNCTIONARY_TO_CATALOG = {
    "보석감정기능사": "보석감정사",
    "염색(날염)기능사": "염색기능사(날염)",
    "염색(침염)기능사": "염색기능사(침염)",
    "신재생에너지발전설비(태양광)기능사": "신재생에너지발전설비기능사(태양광)",
    "이용기능사": "이용사",
    "항공전기‧전자정비기능사": "항공전기·전자정비기능사",
}


def source_document() -> dict:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    source = next(
        (item for item in manifest["documents"] if item["filename"] == PDF.name),
        None,
    )
    if source is None or source["source_page"] != SOURCE_PAGE:
        raise ValueError("Official MOEL document manifest is missing or changed")
    digest = hashlib.sha256(PDF.read_bytes()).hexdigest()
    if digest != EXPECTED_SHA256 or source["sha256"] != digest:
        raise ValueError("2027 PDF digest changed; review its layout before parsing")
    return source


def cell(page: fitz.Page, x0: float, x1: float, y0: float, y1: float) -> str:
    return page.get_text(clip=fitz.Rect(x0 + .2, y0, x1 - .2, y1)).strip()


def parse_dates(text: str) -> list[str]:
    dates = []
    for month, day, weekday in DATE_RE.findall(text):
        value = date(2027, int(month), int(day))
        if WEEKDAY[value.weekday()] != weekday:
            raise ValueError(f"PDF date/weekday conflict: {value} ({weekday}) in {text!r}")
        dates.append(value.isoformat())
    return dates


def date_pair(text: str, *, may_exclude: bool = False) -> tuple[str, str]:
    dates = parse_dates(text)
    if not dates or len(dates) not in (1, 2):
        if not (may_exclude and "제외" in text and len(dates) == 3):
            raise ValueError(f"Expected one date or one range: {text!r}: {dates}")
    if len(dates) == 3:
        dates = dates[:2]  # third date is the explicit excluded holiday
    if dates[0] > dates[-1]:
        raise ValueError(f"Reversed date range: {text!r}")
    return dates[0], dates[-1]


def parse_functionary_dates(doc: fitz.Document) -> dict[int, dict]:
    page = doc[8]
    if "4) 기능사" not in page.get_text():
        raise ValueError("Expected 기능사 schedule is absent on PDF page 9")
    result = {}
    for expected_round, (y0, y1) in enumerate(REGULAR_FUNCTIONARY_ROWS, 1):
        cells = [cell(page, x0, x1, y0, y1) for x0, x1 in DATE_COLUMNS]
        if cells[0] != f"제{expected_round}회":
            raise ValueError(f"PDF page 9 round changed: {cells[0]!r}")
        written_registration = date_pair(cells[1], may_exclude=True)
        written_exam = date_pair(cells[2])
        written_results = parse_dates(cells[3])
        practical_registration = date_pair(cells[4])
        practical_exam = date_pair(cells[5])
        practical_results = parse_dates(cells[6])
        if len(written_results) != 1 or len(practical_results) != 2:
            raise ValueError(f"Unexpected result dates in round {expected_round}")
        result[expected_round] = {
            "source_page": 9,
            "raw_cells": cells,
            "written": {
                "registration": written_registration,
                "exam": written_exam,
                "results": written_results,
            },
            "practical": {
                "registration": practical_registration,
                "exam": practical_exam,
                "results": practical_results,
            },
        }
    return result


def characters(page: fitz.Page) -> list[tuple[float, float, str]]:
    result = []
    for block in page.get_text("rawdict")["blocks"]:
        for line in block.get("lines", ()):
            for span in line["spans"]:
                for char in span["chars"]:
                    x0, y0, x1, y1 = char["bbox"]
                    result.append(((x0 + x1) / 2, (y0 + y1) / 2, char["c"]))
    return result


def lines_in_column(chars: list[tuple[float, float, str]], x0: float,
                    x1: float, y0: float, y1: float) -> list[tuple[float, str]]:
    selected = sorted(
        ((y, x, text) for x, y, text in chars
         if x0 + .3 <= x < x1 - .3 and y0 <= y < y1),
        key=lambda item: (item[0], item[1]),
    )
    lines: list[list[tuple[float, float, str]]] = []
    for item in selected:
        if not lines or abs(lines[-1][0][0] - item[0]) > 2.5:
            lines.append([item])
        else:
            lines[-1].append(item)
    return [(sum(row[0] for row in line) / len(line),
             "".join(item[2] for item in sorted(line, key=lambda item: item[1])).strip())
            for line in lines]


def normalized(value: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value))


def parse_functionary_subjects(doc: fitz.Document) -> list[dict]:
    subjects = []
    for page_index, min_y, left, right in FUNCTIONARY_TABLES:
        page = doc[page_index]
        chars = characters(page)
        for side, (name_x0, name_x1, kind_x1, round_x1) in (
            ("left", left), ("right", right)
        ):
            anchors = [
                (y, normalized(text)) for y, text in
                lines_in_column(chars, kind_x1, round_x1, min_y, page.rect.height)
                if ROUND_RE.fullmatch(normalized(text))
                or normalized(text) in ("상시", "미시행")
            ]
            for index, (anchor_y, round_text) in enumerate(anchors):
                low = (anchors[index - 1][0] + anchor_y) / 2 if index else anchor_y - 14
                high = (anchor_y + anchors[index + 1][0]) / 2 if index + 1 < len(anchors) else anchor_y + 15
                name_lines = lines_in_column(chars, name_x0, name_x1, low, high)
                name = normalized("".join(text for _, text in name_lines))
                kind_lines = lines_in_column(chars, name_x1, kind_x1, low, high)
                kind = normalized("".join(text for _, text in kind_lines))
                rounds = [int(value) for value in re.findall(r"[1-4]", round_text)]
                if not name:
                    raise ValueError(f"Missing subject on PDF page {page_index + 1} {side} y={anchor_y}")
                subjects.append({
                    "pdf_page": page_index + 1,
                    "side": side,
                    "name": name,
                    "rounds_raw": round_text,
                    "rounds": rounds,
                    "has_written": "-" not in kind,
                    "kind_raw": kind,
                    "anchor_y": round(anchor_y, 1),
                })
    return subjects


def catalog_index(connection: sqlite3.Connection) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    for qualification_id, name, grade in connection.execute(
        "SELECT id, name, grade FROM qualification "
        "WHERE family = 'national_technical' AND grade = '기능사'"
    ):
        result.setdefault(normalized(name), []).append(qualification_id)
    return result


def build_events(subjects: list[dict], dates: dict[int, dict],
                 catalog: dict[str, list[str]], source: dict) -> tuple[list[dict], list[dict]]:
    events = []
    audit_subjects = []
    seen = set()
    for subject in subjects:
        key = normalized(subject["name"] + "기능사")
        matches = catalog.get(key, [])
        if not matches and key in PDF_FUNCTIONARY_TO_CATALOG:
            matches = catalog.get(normalized(PDF_FUNCTIONARY_TO_CATALOG[key]), [])
        if subject["rounds_raw"] in ("상시", "미시행"):
            status = "no_regular_date"
        elif len(matches) == 1:
            status = "matched"
        elif not matches:
            status = "unmatched"
        else:
            status = "ambiguous"
        row = {**subject, "candidate_qualification_name": key,
               "qualification_ids": matches, "status": status}
        audit_subjects.append(row)
        if status != "matched":
            continue
        if not subject["rounds"]:
            raise ValueError(f"Matched subject has no rounds: {subject}")
        qualification_id = matches[0]
        catalog_name = PDF_FUNCTIONARY_TO_CATALOG.get(key, key)
        for number in subject["rounds"]:
            if number not in dates:
                raise ValueError(f"Unknown regular round {number}: {subject}")
            for phase in (("written", "필기"), ("practical", "실기")):
                if phase[0] == "written" and not subject["has_written"]:
                    continue
                unique = (qualification_id, number, phase[0])
                if unique in seen:
                    raise ValueError(f"Duplicate 2027 qualification/round/phase: {unique}")
                seen.add(unique)
                dates_for_phase = dates[number][phase[0]]
                raw = {
                    "pdf_page_subject": subject["pdf_page"],
                    "pdf_page_schedule": dates[number]["source_page"],
                    "side": subject["side"],
                    "subject_label": subject["name"],
                    "rounds_raw": subject["rounds_raw"],
                    "round": number,
                    "phase": phase[0],
                    "date_cells": dates[number]["raw_cells"],
                    "date_details": dates_for_phase,
                    "registration_excludes_holiday":
                        "제외" in dates[number]["raw_cells"][1] if phase[0] == "written" else False,
                }
                event = empty_event(
                    f"{SOURCE_ID}:{qualification_id}:{number}:{phase[0]}",
                    SOURCE_ID, subject["pdf_page"], catalog_name, raw,
                )
                registration_start, registration_end = dates_for_phase["registration"]
                exam_start, exam_end = dates_for_phase["exam"]
                results = dates_for_phase["results"]
                event.update(
                    source_record_id=f"pdf:{subject['pdf_page']}:{subject['side']}:{key}:{number}:{phase[0]}",
                    source_record_url=source["download_url"],
                    qualification_id=qualification_id,
                    exam_title=f"2027년 정기 기능사 제{number}회",
                    exam_kind="정기검정",
                    round_label=f"2027년 정기 기능사 {number}회",
                    phase=phase[0],
                    phase_raw=phase[1],
                    schedule_year="2027",
                    schedule_year_basis="official_announcement",
                    registration_start=registration_start,
                    registration_end=registration_end,
                    exam_date_raw=dates[number]["raw_cells"][2 if phase[0] == "written" else 5],
                    exam_start=exam_start,
                    exam_end=exam_end,
                    result_date=results[0],
                    result_date_end=results[-1] if len(results) > 1 else None,
                )
                events.append(event)
    return events, audit_subjects


def import_events(connection: sqlite3.Connection, events: list[dict], source: dict) -> None:
    source_row = {
        "id": SOURCE_ID,
        "title": "고용노동부 공고 제2026-518호: 2027년도 국가기술자격 검정시행계획",
        "provider": "고용노동부",
        "source_url": SOURCE_PAGE,
        "raw_path": str(PDF.relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": source["retrieved_at_kst"],
        "source_modified_at": "2026-11-23",
        "sha256": EXPECTED_SHA256,
        "rows": len(events),
    }
    connection.execute("PRAGMA foreign_keys = ON")
    with connection:
        upsert_source(connection, source_row)
        connection.execute("DELETE FROM exam_event WHERE source_id = ?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, events)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--import", dest="do_import", action="store_true",
                        help="Replace this source's rows in catalog.sqlite3 after audit review")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    args = parser.parse_args()
    source = source_document()
    doc = fitz.open(PDF)
    if len(doc) != 81:
        raise ValueError("Expected 81 pages in the reviewed official PDF")
    dates = parse_functionary_dates(doc)
    subjects = parse_functionary_subjects(doc)
    connection = sqlite3.connect(DB, timeout=30)
    try:
        catalog = catalog_index(connection)
        events, audit_subjects = build_events(subjects, dates, catalog, source)
        counts = Counter(row["status"] for row in audit_subjects)
        audit = {
            "official_notice": SOURCE_PAGE,
            "source_pdf": str(PDF),
            "sha256": EXPECTED_SHA256,
            "scope": "2027 regular 기능사; school-only exemption and rolling exams excluded",
            "source_subject_count": len(subjects),
            "status_counts": dict(counts),
            "event_count": len(events),
            "dates_by_round": dates,
            "programming_functionary": [row for row in audit_subjects
                                         if row["name"] == "프로그래밍"],
            "unmatched_or_ambiguous": [row for row in audit_subjects
                                       if row["status"] in ("unmatched", "ambiguous")],
            "events_sample": [event for event in events
                              if event["qualification_name"] == "프로그래밍기능사"],
            "all_subjects": audit_subjects,
        }
        args.audit_output.write_text(
            json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        if args.do_import:
            import_events(connection, events, source)
        print(json.dumps({
            "audit": str(args.audit_output),
            "subjects": len(subjects),
            "status_counts": dict(counts),
            "events": len(events),
            "imported": args.do_import,
        }, ensure_ascii=False))
    finally:
        connection.close()


if __name__ == "__main__":
    main()
