"""Import still-upcoming 2026 CBT dates in Kuksiwon's official 2026–2027 plan.

The official 2027 profession pages were collected separately. This importer
only adds the three autumn 2026 stages that those pages do not show.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import fitz

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
PDF = ROOT / "raw" / "kuksiwon_cbt_2026_2027_plan.pdf"
AUDIT = ROOT / "audit_kuksiwon_cbt_2026_fall.json"
SOURCE_ID = "kuksiwon-2026-fall-cbt"
SOURCE_URL = "https://www.kuksiwon.or.kr/notice/brd/m_51/view.do?etc1=01&itm_seq_1=1&seq=3974"
PDF_SHA256 = "624da66932a1292e64de68f6a078184a524f240a2f0f5bf50a87a642d3290d6d"
DATE = re.compile(r"(\d{4})\.\s*(\d{1,2})\.\s*(\d{1,2})\.")
END_MONTH_DAY = re.compile(r"~\s*(\d{1,2})\.\s*(\d{1,2})\.")


def iso_date(text: str) -> str:
    match = DATE.search(text)
    if not match:
        raise ValueError(f"Expected full official exam date: {text!r}")
    return date(*map(int, match.groups())).isoformat()


def official_rows() -> list[dict]:
    raw = PDF.read_bytes()
    if hashlib.sha256(raw).hexdigest() != PDF_SHA256:
        raise ValueError("Official Kuksiwon CBT plan has changed; check its dates")
    with fitz.open(stream=raw, filetype="pdf") as document:
        if len(document) != 18 or "공고 제 2026 – 81호" not in document[0].get_text():
            raise ValueError("Unexpected official Kuksiwon CBT plan")
        page = document[3].get_text()
    if "2. 시험일정" not in page or "필기시험(컴퓨터시험(CBT)) 지역" not in page:
        raise ValueError("Official CBT schedule table not found on page 4")

    sections = []
    anchors = (
        "1급 응급구조사(제32회)",
        "1‧2급 언어재활사(제15회)",
        "안경사(제39회)",
        "한약사(제28회)",
    )
    indices = [page.index(anchor) for anchor in anchors]
    if indices != sorted(indices):
        raise ValueError("Official CBT row order changed")
    for index in range(3):
        sections.append(page[indices[index]:indices[index + 1]])

    expected = (
        ("응급구조사", "1급", 32, "2026-08-25", "2026-09-01", "2026-11-28", "2026-12-09"),
        ("언어재활사", "1급 및 2급", 15, "2026-09-02", "2026-09-09", "2026-12-05", "2026-12-23"),
        ("안경사", "", 39, "2026-09-02", "2026-09-09", "2026-12-19", "2027-01-08"),
    )
    rows = []
    for index, (name, grade, round_no, reg_start, reg_end, exam_day, result_day) in enumerate(expected):
        section = sections[index]
        dates = [iso_date(match[0]) for match in DATE.finditer(section)]
        registration_start = dates[0]
        end_match = END_MONTH_DAY.search(section)
        if not end_match:
            raise ValueError(f"No registration end in official CBT row: {name}")
        registration_end = date(2026, int(end_match[1]), int(end_match[2])).isoformat()
        if index == 0:
            labelled = [iso_date(match[0]) for match in re.finditer(
                r"필기:\s*\d{4}\.\s*\d{1,2}\.\s*\d{1,2}\.", section
            )]
            if len(labelled) != 3:
                raise ValueError("Unexpected 1급 응급구조사 CBT stage rows")
            actual_exam, actual_result = labelled[1:]
        else:
            if len(dates) != 4:
                raise ValueError(f"Unexpected CBT row date fields for {name}: {dates}")
            actual_exam, actual_result = dates[2:]
        if ((registration_start, registration_end, actual_exam, actual_result)
                != (reg_start, reg_end, exam_day, result_day)
                or not registration_end < actual_exam < actual_result):
            raise ValueError(f"Reviewed official CBT date changed for {name}")
        rows.append({
            "name": name, "grade": grade, "round": round_no,
            "registration_start": registration_start,
            "registration_end": registration_end,
            "exam_date": actual_exam, "result_date": actual_result,
            "source_pdf_page": 4, "source_table_row": index + 1,
        })
    return rows


def build_events(rows: list[dict], connection: sqlite3.Connection) -> list[dict]:
    events = []
    for source_row, row in enumerate(rows, start=1):
        identifier = "NP:" + row["name"]
        identity = connection.execute(
            "SELECT id,name,family,status FROM qualification WHERE id=?", (identifier,),
        ).fetchone()
        if identity != (identifier, row["name"], "national_professional", None):
            raise ValueError(f"Current Kuksiwon qualification changed: {identity}")
        existing = connection.execute(
            "SELECT source_id,exam_title FROM exam_event WHERE qualification_id=? "
            "AND exam_start=? AND phase='written' AND source_id<>?",
            (identifier, row["exam_date"], SOURCE_ID),
        ).fetchall()
        if existing:
            if not (row["name"] == "응급구조사" and len(existing) == 1
                    and existing[0][0] == "kuksiwon-2026-fall-pbt"
                    and "2급" in existing[0][1]):
                raise ValueError(f"Another event already describes {row['name']} {row['exam_date']}")
        grade_name = f"{row['grade']} {row['name']}" if row["grade"] else row["name"]
        event = empty_event(
            f"{SOURCE_ID}:{source_row}", SOURCE_ID, source_row, row["name"], row,
        )
        event.update(
            source_record_id=f"3974:pdf:page:4:row:{row['source_table_row']}",
            source_record_url=SOURCE_URL,
            qualification_id=identifier,
            qualification_type="국가전문자격",
            exam_title=f"2026년도 제{row['round']}회 {grade_name} 국가시험 필기",
            exam_kind="국가시험",
            round_label=f"제{row['round']}회",
            phase="written",
            phase_raw="필기(CBT)",
            schedule_year="2026",
            schedule_year_basis="official_exam_date",
            registration_start=row["registration_start"],
            registration_end=row["registration_end"],
            online_registration_raw=f"{row['registration_start']}~{row['registration_end']}",
            online_registration_start=row["registration_start"],
            online_registration_end=row["registration_end"],
            exam_date_raw=row["exam_date"],
            exam_start=row["exam_date"],
            exam_end=row["exam_date"],
            result_date=row["result_date"],
        )
        events.append(event)
    return events


def apply(connection: sqlite3.Connection, events: list[dict]) -> None:
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "2026년도 하반기 및 2027년도 상반기 보건의료인국가시험 CBT 시행계획",
            "provider": "한국보건의료인국가시험원",
            "source_url": SOURCE_URL,
            "raw_path": str(PDF.relative_to(ROOT)).replace("\\", "/"),
            "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
            "source_modified_at": "2026-07-13",
            "sha256": PDF_SHA256,
            "rows": len(events),
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, events)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    rows = official_rows()
    with sqlite3.connect(args.database, timeout=30) as connection:
        events = build_events(rows, connection)
        if args.apply:
            apply(connection, events)
    AUDIT.write_text(json.dumps({
        "source_url": SOURCE_URL,
        "source_modified_at": "2026-07-13",
        "pdf_sha256": PDF_SHA256,
        "events": rows,
        "already_saved_from_other_official_sources": [
            "2027년도 의사, 치과의사, 한의사, 조산사, 약사, 한약사, 보건교육사, 보조공학사, 장애인재활상담사",
        ],
        "applied": args.apply,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"applied": args.apply, "events": len(events),
                      "qualifications": len({e["qualification_id"] for e in events})}))


if __name__ == "__main__":
    main()
