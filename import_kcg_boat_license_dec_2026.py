"""Import remaining December 2026 boat licence exams from the KCG notice.

The official one-page PDF has distinct date columns by month and row per site.
Only its December column is imported, with PDF-coordinate and weekday checks.
PC written examinations are rolling appointments without a published exact
date per applicant, so they are intentionally not represented as fixed events.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import fitz

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
PDF = ROOT / "raw" / "kcg_boat_license_2026_notice.pdf"
DB = ROOT / "catalog.sqlite3"
AUDIT = ROOT / "audit_kcg_boat_license_dec_2026.json"
SOURCE_ID = "kcg-boat-licence-2026-dec"
NOTICE_URL = "https://boat.kcg.go.kr/home/custCnter/ntcInfo/infoView2.do"
PDF_URL = "https://boat.kcg.go.kr/home/downloadfile.do?fname=26%EB%85%84%20%EC%A1%B0%EC%A2%85%EB%A9%B4%ED%97%88%EC%8B%9C%ED%96%89%20%EA%B3%B5%EA%B3%A0%EB%AC%B8.pdf&fid=8609"
PDF_SHA256 = "56d41005bf12750d2dfa2f6e279993bbb04c3ee996efb9467888693c01aa9439"
QID = "NP:동력수상레저기구조종면허"
KOREAN_WEEKDAY = "월화수목금토일"


def published_rows() -> list[dict]:
    if hashlib.sha256(PDF.read_bytes()).hexdigest() != PDF_SHA256:
        raise ValueError("KCG PDF bytes changed; manually review before importing")
    with fitz.open(PDF) as doc:
        if len(doc) != 1:
            raise ValueError("Unexpected KCG PDF page count")
        page = doc[0]
        content = page.get_text()
        for marker in (
            "해양경찰청 공고 제2026 - 10호",
            "2026년 동력수상레저기구 조종면허시험 시행 공고",
            "시험 일정/장소는 사정에 따라 변경 가능",
            "<실기시험 일정>",
        ):
            if marker not in content:
                raise ValueError(f"Missing KCG notice marker: {marker}")
        lines = []
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                x, y = line["bbox"][:2]
                lines.append((round(x, 1), round(y, 1), "".join(span["text"] for span in line["spans"]).strip()))

    rows = []
    for row_index, (x, y, label) in enumerate(lines):
        if not (70 <= x <= 101):
            continue
        if 780 <= y <= 890:
            kind, phase, grade = "특별 필기", "written", "일반 1급/2급 및 요트"
        elif 990 <= y <= 1710:
            kind, phase, grade = "일반조종 실기", "practical", "일반 1급/2급"
        elif 1710 <= y <= 1950:
            kind, phase, grade = "요트조종 실기", "practical", "요트"
        else:
            continue
        december = [value for xx, yy, value in lines if xx > 1210 and abs(yy - y) < 1.5]
        if len(december) != 1:
            raise ValueError(f"December cell missing or ambiguous: {label} at {y}")
        if december[0] == "-":
            continue
        pieces = re.findall(r"(\d{1,2})\(([월화수목금토일])\)", december[0])
        if not pieces or len(pieces) != december[0].count("("):
            raise ValueError(f"Cannot parse December date cell: {label} {december[0]}")
        for day_text, weekday in pieces:
            scheduled = date(2026, 12, int(day_text))
            if KOREAN_WEEKDAY[scheduled.weekday()] != weekday:
                raise ValueError(f"Wrong weekday in KCG calendar: {label} {december[0]}")
            rows.append({
                "kind": kind, "phase": phase, "grade": grade,
                "site": label, "date": scheduled.isoformat(),
                "pdf_cell": december[0], "pdf_y": y,
            })
    if len({(r["kind"], r["site"], r["date"]) for r in rows}) != len(rows):
        raise ValueError("Duplicate site and date in December calendar")
    if len(rows) < 40 or len({r["site"] for r in rows if r["kind"] == "일반조종 실기"}) != 24:
        raise ValueError("KCG calendar extraction is incomplete")
    return sorted(rows, key=lambda row: (row["date"], row["kind"], row["site"]))


def events_from(rows: list[dict]) -> list[dict]:
    events = []
    for line_number, row in enumerate(rows, 1):
        slug = f"{row['phase']}:{row['grade']}:{row['site']}:{row['date']}"
        event = empty_event(
            f"{SOURCE_ID}:{slug}", SOURCE_ID, line_number, "동력수상레저기구조종면허",
            {"source_pdf": PDF_URL, "sha256": PDF_SHA256, **row,
             "notice": "연간 공고이며 장소/일정 변경 가능; 예약 가능 여부는 시험장 확인"},
        )
        event.update(
            source_record_id=f"KCG:boat:2026:{slug}", source_record_url=PDF_URL,
            qualification_id=QID, qualification_type="국가전문자격",
            exam_title=f"2026년 동력수상레저기구 조종면허 {row['kind']} ({row['grade']})",
            exam_kind="동력수상레저기구 조종면허시험", round_label=f"{row['kind']} {row['site']}",
            phase=row["phase"], phase_raw=row["kind"], schedule_year="2026",
            schedule_year_basis="official_annual_notice",
            exam_date_raw=f"2026년 12월 {int(row['date'][-2:])}일 ({row['site']})",
            exam_start=row["date"], exam_end=row["date"],
            exam_location=f"{row['site']} 조종면허시험장",
        )
        events.append(event)
    return events


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    rows = published_rows()
    events = events_from(rows)
    report = {
        "source_id": SOURCE_ID, "status": "published_and_imported" if args.apply else "verified_not_applied",
        "official_notice": f"{NOTICE_URL} (POST pstg_no=1014)", "official_pdf": PDF_URL,
        "pdf_sha256": PDF_SHA256, "qualification_id": QID,
        "exam_count": len(events),
        "by_kind": {kind: sum(row["kind"] == kind for row in rows) for kind in sorted({row["kind"] for row in rows})},
        "first_exam": rows[0]["date"], "last_exam": rows[-1]["date"],
        "caveat": "KCG says schedules/venues may change and each site has limited seats. The annual notice lists PC written exams as rolling through December 31 without individual dates; those were not imported. Grades are shown in each event title.",
        "events": rows,
    }
    if args.apply:
        with sqlite3.connect(DB, timeout=30) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            if connection.execute("SELECT id,name,family FROM qualification WHERE id=?", (QID,)).fetchone() != (QID, "동력수상레저기구조종면허", "national_professional"):
                raise ValueError("Boat licence catalog identity changed")
            with connection:
                upsert_source(connection, {
                    "id": SOURCE_ID,
                    "title": "2026년 동력수상레저기구 조종면허시험 시행 공고",
                    "provider": "해양경찰청", "source_url": PDF_URL,
                    "raw_path": str(PDF.relative_to(ROOT)).replace("\\", "/"),
                    "retrieved_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
                    "source_modified_at": "2026-07-15", "sha256": PDF_SHA256,
                    "rows": len(events),
                })
                connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
                connection.executemany(INSERT_EVENT, events)
    AUDIT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: report[key] for key in ("source_id", "status", "exam_count", "by_kind", "first_exam", "last_exam")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
