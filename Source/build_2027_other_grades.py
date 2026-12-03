"""Audit and optionally import 2027 regular non-기능사 exam periods.

The official MOEL PDF has grade-wide schedules (PDF page 8) and separate
subject/round tables (PDF pages 16-21). Dates are attached only when both
tables agree and the subject has a unique exact-name match in the catalog.

    python build_2027_other_grades.py
    python build_2027_other_grades.py --import

This file has a separate source_id from build_2027_pdf_events.py (기능사).
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
from collections import Counter
from pathlib import Path

import fitz

from build_2027_pdf_events import (
    DB, PDF, ROOT, SOURCE_PAGE, EXPECTED_SHA256, cell, characters,
    date_pair, lines_in_column, normalized, parse_dates, source_document,
)
from build_exam_events import INSERT_EVENT, empty_event, upsert_source


SOURCE_ID = "moel-2027-other-grades-plan"
AUDIT = ROOT / "audit_2027_other_grades.json"
# The official 기술사 table has two disjoint interview application windows per
# round. Keep the first window in the ordinary date pair, and preserve both in
# the raw registration field without pretending the gap is open for applications.
TECH_ORAL_REGISTRATION_WINDOWS = {
    141: (("2027-03-08", "2027-03-11"), ("2027-03-29", "2027-04-01")),
    142: (("2027-06-21", "2027-06-24"), ("2027-07-05", "2027-07-08")),
    143: (("2027-09-20", "2027-09-23"), ("2027-11-01", "2027-11-04")),
}
TECH_ORAL_REGISTRATION_PDF_TEXT = {
    141: ("3. 8(월)∼\n3. 11.(목)", "3. 29.(월)∼\n4. 1.(목)"),
    142: ("6. 21.(월)∼\n6. 24.(목)", "7. 5.(월)∼\n7. 8.(목)"),
    143: ("9. 20.(월)∼\n9. 23.(목)", "11. 1.(월)∼\n11. 4.(목)"),
}


def tech_oral_registration_raw(round_number: int) -> str:
    return ", ".join(
        f"{start.replace('-', '.')} ~ {end.replace('-', '.')}"
        for start, end in TECH_ORAL_REGISTRATION_WINDOWS[round_number]
    )
ROUND_RE = re.compile(r"^[1-3](?:[·‧⋅∙][1-3])*$")
# 2027 PDF names not yet reflected by the 2026 Q-Net qualification catalog.
# The PDF itself labels 산림종묘기사 as "구. 임업종묘기사" (page 25), and
# Q-Net separately announces 기상기후기사 as the 2027 name of 기상기사.
MOEL_2027_RENAMES = {
    "기상기후기사": "기상기사",
    "산림종묘기사": "임업종묘기사",
}
# Zero-based PDF page, minimum/maximum article-table Y. The last page changes
# to the 기능사 table below Y=305, so do not read it as 기사 subjects.
ARTICLE_PAGES = ((17, 170, 745), (18, 115, 755), (19, 120, 755), (20, 120, 300))
ARTICLE_COLUMNS = (
    ("left", 124.9, 205.9, 246.6, 293.2),
    ("right", 367.6, 448.8, 489.5, 536.0),
)
ARTICLE_DATE_X = (58.0, 89.4, 142.6, 193.0, 251.9, 320.9, 370.1, 423.4, 476.5, 535.4)
ARTICLE_DATE_Y = ((636.0, 673.8), (673.9, 714.9), (715.0, 764.5))
HIGH_COLUMNS = {
    "기술사": (("left", 130.5, 230.6, 289.2), ("right", 356.3, 459.1, 517.6)),
    "기능장": (("left", 151.7, 244.7, 294.6), ("right", 379.0, 471.9, 521.7)),
}
HIGH_PAGES = {
    "기술사": ((15, 155, 770), (16, 95, 350)),
    "기능장": ((16, 420, 735),),
}
HIGH_DATE_GRIDS = {
    "기술사": {
        "x": (58.0, 104.2, 157.5, 207.8, 266.7, 335.7, 385.0, 438.2, 488.6, 533.4),
        "y": ((238.0, 280.1), (280.2, 336.4), (336.5, 392.5)),
        "rounds": (141, 142, 143),
    },
    "기능장": {
        "x": (58.8, 95.7, 149.0, 199.3, 258.2, 325.9, 376.5, 429.7, 480.1, 536.1),
        "y": ((481.0, 512.8), (512.9, 546.0)),
        "rounds": (81, 82),
    },
}


def schedule_dates(doc: fitz.Document) -> dict[int, dict]:
    page = doc[7]
    if "3) 기사(산업기사·서비스분야)" not in page.get_text():
        raise ValueError("Expected 기사 schedule heading is absent on PDF page 8")
    dates = {}
    for number, (y0, y1) in enumerate(ARTICLE_DATE_Y, 1):
        cells = [cell(page, ARTICLE_DATE_X[i], ARTICLE_DATE_X[i + 1], y0, y1)
                 for i in range(len(ARTICLE_DATE_X) - 1)]
        if cells[0] != f"제{number}회":
            raise ValueError(f"PDF page 8 article round changed: {cells[0]!r}")
        written_registration = date_pair(cells[1])
        written_exam = date_pair(cells[2])
        written_results = parse_dates(cells[3])
        practical_registration = date_pair(cells[6])
        practical_exam = date_pair(cells[7])
        practical_results = parse_dates(cells[8])
        if len(written_results) != 1 or len(practical_results) != 2:
            raise ValueError(f"Unexpected result date count in article round {number}")
        dates[number] = {
            "source_page": 8,
            "raw_cells": cells,
            "written": {"registration": written_registration, "exam": written_exam,
                        "results": written_results, "raw_exam": cells[2]},
            "practical": {"registration": practical_registration, "exam": practical_exam,
                          "results": practical_results, "raw_exam": cells[7]},
        }
    return dates


def round_cell(text: str) -> bool:
    value = normalized(text)
    return bool(ROUND_RE.fullmatch(value) or value in ("♤", "미시행"))


def subjects(doc: fitz.Document) -> list[dict]:
    result = []
    for page_index, min_y, max_y in ARTICLE_PAGES:
        chars = characters(doc[page_index])
        for side, name_x0, first_x0, second_x0, second_x1 in ARTICLE_COLUMNS:
            first = [(y, normalized(v)) for y, v in
                     lines_in_column(chars, first_x0, second_x0, min_y, max_y)
                     if round_cell(v)]
            second = [(y, normalized(v)) for y, v in
                      lines_in_column(chars, second_x0, second_x1, min_y, max_y)
                      if round_cell(v)]
            if len(first) != len(second):
                raise ValueError(f"Article columns disagree on page {page_index + 1} {side}: "
                                 f"{len(first)} != {len(second)}")
            for index, ((y1, round1), (y2, round2)) in enumerate(zip(first, second)):
                if abs(y1 - y2) > 5:
                    raise ValueError(f"Article row alignment failed on page {page_index + 1}: {y1}, {y2}")
                y = (y1 + y2) / 2
                prev_y = (first[index - 1][0] + second[index - 1][0]) / 2 if index else y - 25
                next_y = (first[index + 1][0] + second[index + 1][0]) / 2 if index + 1 < len(first) else y + 25
                name_lines = lines_in_column(chars, name_x0, first_x0,
                                             (prev_y + y) / 2, (y + next_y) / 2)
                name = normalized("".join(text for _, text in name_lines))
                if not name:
                    raise ValueError(f"Missing article subject name on page {page_index + 1} {side} y={y}")
                result.append({
                    "pdf_page": page_index + 1,
                    "side": side,
                    "anchor_y": round(y, 1),
                    "name": name,
                    "기사": round1,
                    "산업기사_서비스": round2,
                })
    return result


def high_schedule_dates(doc: fitz.Document) -> dict[str, dict[int, dict]]:
    page = doc[7]
    technologist_text = page.get_text().split("1) 기술사", 1)[1].split("2) 기능장", 1)[0]
    for number, markers in TECH_ORAL_REGISTRATION_PDF_TEXT.items():
        round_text = technologist_text.split(f"제{number}회", 1)[1]
        if number < 143:
            round_text = round_text.split(f"제{number + 1}회", 1)[0]
        if not all(marker in round_text for marker in markers):
            raise ValueError(f"Official 기술사 면접 접수 기간 changed in round {number}")
    result = {}
    for grade, grid in HIGH_DATE_GRIDS.items():
        dates = {}
        for number, (y0, y1) in zip(grid["rounds"], grid["y"]):
            x = grid["x"]
            cells = [cell(page, x[i], x[i + 1], y0, y1) for i in range(len(x) - 1)]
            if cells[0] != f"제{number}회":
                raise ValueError(f"PDF page 8 {grade} round changed: {cells[0]!r}")
            written_registration = date_pair(cells[1])
            written_exam = date_pair(cells[2])
            written_results = parse_dates(cells[3])
            practical_registration = (
                TECH_ORAL_REGISTRATION_WINDOWS[number][0]
                if grade == "기술사" else date_pair(cells[6])
            )
            practical_exam = date_pair(cells[7])
            practical_results = parse_dates(cells[8])
            if len(written_results) != 1:
                raise ValueError(f"Unexpected {grade} written result count in round {number}")
            if len(practical_results) != (1 if grade == "기술사" else 2):
                raise ValueError(f"Unexpected {grade} practical result count in round {number}")
            dates[number] = {
                "source_page": 8,
                "raw_cells": cells,
                "written": {"registration": written_registration,
                            "exam": written_exam, "results": written_results,
                            "raw_exam": cells[2]},
                "practical_or_oral" if grade == "기술사" else "practical": {
                    "registration": practical_registration,
                    "registration_periods": TECH_ORAL_REGISTRATION_WINDOWS[number]
                    if grade == "기술사" else None,
                    "registration_raw": tech_oral_registration_raw(number)
                    if grade == "기술사" else None,
                    "exam": practical_exam, "results": practical_results,
                    "raw_exam": cells[7]},
            }
        result[grade] = dates
    return result


def high_subjects(doc: fitz.Document) -> list[dict]:
    result = []
    for grade, pages in HIGH_PAGES.items():
        round_pattern = (r"(?:141|142|143)(?:[·‧⋅∙](?:141|142|143))*"
                         if grade == "기술사" else r"(?:81|82)(?:[·‧⋅∙](?:81|82))*")
        for page_index, min_y, max_y in pages:
            chars = characters(doc[page_index])
            for side, name_x0, round_x0, round_x1 in HIGH_COLUMNS[grade]:
                anchors = [(y, normalized(v)) for y, v in
                           lines_in_column(chars, round_x0, round_x1, min_y, max_y)
                           if re.fullmatch(round_pattern, normalized(v))]
                for index, (y, rounds) in enumerate(anchors):
                    prev_y = anchors[index - 1][0] if index else y - 25
                    next_y = anchors[index + 1][0] if index + 1 < len(anchors) else y + 25
                    name_lines = lines_in_column(chars, name_x0, round_x0,
                                                 (prev_y + y) / 2, (y + next_y) / 2)
                    name = normalized("".join(text for _, text in name_lines))
                    if not name:
                        raise ValueError(f"Missing {grade} subject on page {page_index + 1} {side} y={y}")
                    result.append({"pdf_page": page_index + 1, "side": side,
                                   "grade": grade, "name": name,
                                   "rounds_raw": rounds, "anchor_y": round(y, 1)})
    return result


def catalog_index(connection: sqlite3.Connection) -> dict[str, list[tuple[str, str, str]]]:
    by_name = {}
    for identifier, name, grade in connection.execute(
        "SELECT id, name, grade FROM qualification WHERE family='national_technical'"
    ):
        by_name.setdefault(normalized(name), []).append((identifier, name, grade or ""))
    return by_name


def match_qualification(stem: str, column: str, catalog: dict) -> list[tuple[str, str, str]]:
    suffix = "기사" if column == "기사" else "산업기사"
    candidates = [normalized(stem + suffix)]
    # The PDF prints the grade after the entire stem (e.g. 소방설비(전기분야) 기사),
    # while the legal qualification name places the grade before the parenthesis.
    if "(" in stem and stem.endswith(")"):
        prefix, parenthesis = stem.split("(", 1)
        candidates.append(normalized(prefix + suffix + "(" + parenthesis))
    for candidate in candidates:
        exact_grade = [(identifier, name, grade)
                       for identifier, name, grade in catalog.get(candidate, []) if grade == suffix]
        if exact_grade:
            return exact_grade
    if column == "기사":
        current_name = MOEL_2027_RENAMES.get(normalized(stem + suffix))
        if current_name:
            return [(identifier, name, grade)
                    for identifier, name, grade in catalog.get(normalized(current_name), [])
                    if grade == "기사"]
    if column == "산업기사_서비스":
        # The PDF's second round column also holds full-name service subjects.
        return [(identifier, name, grade) for identifier, name, grade in catalog.get(stem, [])
                if grade not in ("기사", "산업기사")]
    return []


def build_events(subject_rows: list[dict], dates: dict[int, dict], catalog: dict,
                 source: dict) -> tuple[list[dict], list[dict]]:
    events = []
    audit_rows = []
    seen = set()
    for subject in subject_rows:
        for column in ("기사", "산업기사_서비스"):
            raw_rounds = subject[column]
            if raw_rounds == "♤":
                continue
            matches = match_qualification(subject["name"], column, catalog)
            if raw_rounds == "미시행":
                status = "no_regular_date"
            elif len(matches) == 1:
                status = "matched"
            elif not matches:
                status = "unmatched"
            else:
                status = "ambiguous"
            audit = {**subject, "column": column, "rounds_raw": raw_rounds,
                     "candidate_matches": matches, "status": status}
            audit_rows.append(audit)
            if status != "matched":
                continue
            rounds = [int(value) for value in re.findall(r"[1-3]", raw_rounds)]
            if not rounds:
                raise ValueError(f"Matched subject has no rounds: {audit}")
            identifier, matched_name, grade = matches[0]
            for number in rounds:
                if number not in dates:
                    raise ValueError(f"Unknown 기사 regular round: {number}")
                for phase, phase_korean in (("written", "필기"), ("practical", "실기")):
                    unique = (identifier, number, phase)
                    if unique in seen:
                        raise ValueError(f"Duplicate article event {unique}")
                    seen.add(unique)
                    period = dates[number][phase]
                    raw = {
                        "pdf_page_subject": subject["pdf_page"],
                        "pdf_page_schedule": 8,
                        "side": subject["side"],
                        "subject_label": subject["name"],
                        "rounds_raw": raw_rounds,
                        "column": column,
                        "round": number,
                        "phase": phase,
                        "date_cells": dates[number]["raw_cells"],
                    }
                    event = empty_event(
                        f"{SOURCE_ID}:{identifier}:{number}:{phase}",
                        SOURCE_ID, subject["pdf_page"], matched_name, raw,
                    )
                    registration_start, registration_end = period["registration"]
                    exam_start, exam_end = period["exam"]
                    results = period["results"]
                    event.update(
                        source_record_id=f"pdf:{subject['pdf_page']}:{subject['side']}:{matched_name}:{number}:{phase}",
                        source_record_url=source["download_url"],
                        qualification_id=identifier,
                        exam_title=f"2027년 정기 {grade or '서비스'} 제{number}회",
                        exam_kind="정기검정",
                        round_label=f"2027년 정기 {grade or '서비스'} {number}회",
                        phase=phase,
                        phase_raw=phase_korean,
                        schedule_year="2027",
                        schedule_year_basis="official_announcement",
                        registration_start=registration_start,
                        registration_end=registration_end,
                        exam_date_raw=period["raw_exam"],
                        exam_start=exam_start,
                        exam_end=exam_end,
                        result_date=results[0],
                        result_date_end=results[-1] if len(results) > 1 else None,
                    )
                    events.append(event)
    return events, audit_rows


def build_high_events(subject_rows: list[dict], dates: dict[str, dict[int, dict]],
                      catalog: dict, source: dict) -> tuple[list[dict], list[dict]]:
    events = []
    audit_rows = []
    seen = set()
    for subject in subject_rows:
        grade = subject["grade"]
        candidate = normalized(subject["name"] + grade)
        matches = [(identifier, name, row_grade)
                   for identifier, name, row_grade in catalog.get(candidate, []) if row_grade == grade]
        if not matches and grade == "기능장":
            # Official qualification names for 이용/미용 use "장" instead of "기능장".
            alternate = normalized(subject["name"] + "장")
            matches = [(identifier, name, row_grade)
                       for identifier, name, row_grade in catalog.get(alternate, [])
                       if row_grade == grade]
        status = "matched" if len(matches) == 1 else "unmatched" if not matches else "ambiguous"
        audit_rows.append({**subject, "candidate_matches": matches, "status": status})
        if status != "matched":
            continue
        identifier, matched_name, _ = matches[0]
        numbers = [int(value) for value in re.findall(r"141|142|143|81|82", subject["rounds_raw"])]
        for number in numbers:
            if number not in dates[grade]:
                raise ValueError(f"Unknown {grade} round {number}: {subject}")
            for phase, phase_korean in (("written", "필기"),
                                        ("practical_or_oral" if grade == "기술사" else "practical",
                                         "면접" if grade == "기술사" else "실기")):
                unique = (identifier, number, phase)
                if unique in seen:
                    raise ValueError(f"Duplicate {grade} event {unique}")
                seen.add(unique)
                period = dates[grade][number][phase]
                raw = {"pdf_page_subject": subject["pdf_page"],
                       "pdf_page_schedule": 8, "side": subject["side"],
                       "subject_label": subject["name"],
                       "rounds_raw": subject["rounds_raw"],
                       "grade": grade, "round": number, "phase": phase,
                       "date_cells": dates[grade][number]["raw_cells"],
                       "registration_periods": period.get("registration_periods")}
                event = empty_event(f"{SOURCE_ID}:{identifier}:{number}:{phase}",
                                    SOURCE_ID, subject["pdf_page"], matched_name, raw)
                registration = period["registration"]
                exam_start, exam_end = period["exam"]
                results = period["results"]
                event.update(
                    source_record_id=f"pdf:{subject['pdf_page']}:{subject['side']}:{matched_name}:{number}:{phase}",
                    source_record_url=source["download_url"],
                    qualification_id=identifier,
                    exam_title=f"2027년 정기 {grade} 제{number}회",
                    exam_kind="정기검정",
                    round_label=f"2027년 정기 {grade} {number}회",
                    phase=phase,
                    phase_raw=phase_korean,
                    schedule_year="2027",
                    schedule_year_basis="official_announcement",
                    registration_start=registration[0] if registration else None,
                    registration_end=registration[1] if registration else None,
                    online_registration_raw=period.get("registration_raw"),
                    exam_date_raw=period["raw_exam"],
                    exam_start=exam_start,
                    exam_end=exam_end,
                    result_date=results[0],
                    result_date_end=results[-1] if len(results) > 1 else None,
                )
                events.append(event)
    return events, audit_rows


def import_events(connection: sqlite3.Connection, events: list[dict], source: dict) -> None:
    source_row = {
        "id": SOURCE_ID,
        "title": "고용노동부 공고 제2026-518호: 2027년도 국가기술자격 검정시행계획 (기술사·기능장·기사·산업기사·서비스)",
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
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, events)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--import", dest="do_import", action="store_true")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    args = parser.parse_args()
    source = source_document()
    doc = fitz.open(PDF)
    if len(doc) != 81:
        raise ValueError("Reviewed 2027 PDF page count changed")
    dates = schedule_dates(doc)
    subject_rows = subjects(doc)
    high_dates = high_schedule_dates(doc)
    high_subject_rows = high_subjects(doc)
    high_counts = Counter(row["grade"] for row in high_subject_rows)
    article_grade_cells = sum(row[column] != "♤" for row in subject_rows
                              for column in ("기사", "산업기사_서비스"))
    if high_counts != {"기술사": 79, "기능장": 29} or article_grade_cells != 230:
        raise ValueError(f"Official subject table count changed: {high_counts}, {article_grade_cells}")
    connection = sqlite3.connect(DB, timeout=30)
    try:
        catalog = catalog_index(connection)
        events, audit_rows = build_events(subject_rows, dates, catalog, source)
        high_events, high_audit_rows = build_high_events(high_subject_rows, high_dates,
                                                        catalog, source)
        events.extend(high_events)
        audit_rows.extend(high_audit_rows)
        for event in events:
            if event["exam_start"] > event["exam_end"]:
                raise ValueError(f"Reversed exam period: {event['id']}")
            if event["registration_start"] and event["registration_start"] > event["registration_end"]:
                raise ValueError(f"Reversed registration period: {event['id']}")
            if event["result_date"] and event["result_date"] < event["exam_start"]:
                raise ValueError(f"Result before exam: {event['id']}")
        counts = Counter(row["status"] for row in audit_rows)
        interesting = {"정보처리기사", "정보처리산업기사", "산업안전기사"}
        audit = {
            "official_notice": SOURCE_PAGE,
            "source_pdf": str(PDF),
            "sha256": EXPECTED_SHA256,
            "scope": "2027 regular 기술사/기능장/기사/산업기사/서비스; excludes no-qualification and no-regular-date cells",
            "source_subject_count": len(subject_rows) + len(high_subject_rows),
            "grade_subject_counts": {"기술사": high_counts["기술사"],
                                     "기능장": high_counts["기능장"],
                                     "기사_산업기사_서비스_nonempty_cells": article_grade_cells},
            "status_counts": dict(counts),
            "event_count": len(events),
            "dates_by_round": dates,
            "high_dates_by_round": high_dates,
            "spot_checks": [event for event in events if event["qualification_name"] in interesting],
            "unmatched_or_ambiguous": [row for row in audit_rows if row["status"] in ("unmatched", "ambiguous")],
            "all_subjects": audit_rows,
        }
        args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n",
                                     encoding="utf-8")
        if args.do_import:
            import_events(connection, events, source)
        print(json.dumps({"subjects": len(subject_rows) + len(high_subject_rows),
                          "status_counts": dict(counts),
                          "events": len(events), "imported": args.do_import}, ensure_ascii=False))
    finally:
        connection.close()


if __name__ == "__main__":
    main()
