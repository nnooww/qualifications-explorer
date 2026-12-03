"""Import the 2027 public PSAT assessment from the official MPM notice.

Run ``python import_psat_2027.py --import`` after the catalog exists. The
downloaded PDF is pinned by hash so a changed notice cannot silently change
saved dates. PSAT is an ability assessment, not a national qualification.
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
DATABASE = ROOT / "catalog.sqlite3"
SNAPSHOT = ROOT / "raw" / "psat_2027_plan.pdf"
AUDIT = ROOT / "audit_psat_2027.json"
SOURCE_URL = (
    "https://www.mpm.go.kr/mpm/comm/noti/mpmNotice/index.jsp?"
    "boardId=bbs_0000000000000205&category=&cntId=1135&mode=view&pageIdx=1"
)
SOURCE_ID = "psat-2027-plan"
QUALIFICATION_ID = "PUBLIC:psat"
QUALIFICATION_NAME = "공직적격성평가(PSAT)"
PROVIDER = "인사혁신처"
EXPECTED_SHA256 = "a25ccb68c07f29b80d9723a4fd517a6086f54e881bdb18df25e96b5d1c4dce62"
KST = timezone(timedelta(hours=9))
DATE = re.compile(r"^(\d{1,2})\.\s*(\d{1,2})\.")


def _iso(value: str) -> str:
    match = DATE.match(value)
    if not match:
        raise ValueError(f"Missing date in PSAT schedule cell: {value!r}")
    return date(2027, int(match.group(1)), int(match.group(2))).isoformat()


def official_rows() -> list[dict]:
    raw = SNAPSHOT.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED_SHA256:
        raise ValueError("PSAT notice PDF changed; review the official schedule")
    with fitz.open(stream=raw, filetype="pdf") as document:
        if len(document) != 5:
            raise ValueError("Unexpected PSAT notice page count")
        first_page = document[0].get_text()
        schedule_page = document[2].get_text()
    if not ("2027년도공직적격성평가(PSAT) 시험계획공고" in first_page
            and "응시연령: 18세이상(2009.12.31. 이전출생자)" in schedule_page
            and "4. 응시원서 제출기간 및 시험 일정" in schedule_page):
        raise ValueError("Unexpected PSAT notice content")
    lines = [line.strip() for line in schedule_page.splitlines() if line.strip()]
    rows = []
    for kind in ("심화", "기본"):
        try:
            start = lines.index(f"PSAT {kind}")
        except ValueError as exc:
            raise ValueError(f"Missing PSAT {kind} schedule") from exc
        cells = lines[start + 1:start + 8]
        if len(cells) != 7 or not all(DATE.match(cell) for cell in cells):
            raise ValueError(f"Incomplete PSAT {kind} schedule")
        registration_start, registration_end = map(_iso, cells[:2])
        exam_date, result_date = map(_iso, cells[5:7])
        if not registration_start <= registration_end < exam_date < result_date:
            raise ValueError(f"Impossible PSAT {kind} date order")
        if (kind == "심화" and (exam_date, result_date) != ("2027-02-27", "2027-03-23")
                or kind == "기본" and (exam_date, result_date) != ("2027-07-10", "2027-08-03")):
            raise ValueError(f"Unexpected PSAT {kind} dates")
        rows.append({
            "kind": kind,
            "registration_start": registration_start,
            "registration_end": registration_end,
            "registration_start_time": cells[0].split()[-1].rstrip("~"),
            "registration_end_time": cells[1].split()[-1],
            "exam_date": exam_date,
            "result_date": result_date,
            "raw_cells": cells,
        })
    return rows


def build_events(rows: list[dict]) -> list[dict]:
    events = []
    for number, row in enumerate(rows, 1):
        event = empty_event(
            f"{SOURCE_ID}:{row['kind']}", SOURCE_ID, number,
            QUALIFICATION_NAME, row,
        )
        event.update(
            source_record_id=f"MPM:2026-594:{row['kind']}",
            source_record_url=SOURCE_URL,
            qualification_id=QUALIFICATION_ID,
            qualification_type="공공 능력시험",
            exam_title=f"2027년 공직적격성평가 {row['kind']}",
            exam_kind=row["kind"],
            round_label=row["kind"],
            phase="unspecified",
            phase_raw=row["kind"],
            schedule_year="2027",
            schedule_year_basis="official_announcement",
            registration_start=row["registration_start"],
            registration_end=row["registration_end"],
            online_registration_raw=(
                f"{row['registration_start']} {row['registration_start_time']} ~ "
                f"{row['registration_end']} {row['registration_end_time']}"
            ),
            online_registration_start=row["registration_start"],
            online_registration_end=row["registration_end"],
            exam_date_raw=row["raw_cells"][5],
            exam_start=row["exam_date"],
            exam_end=row["exam_date"],
            result_date=row["result_date"],
        )
        events.append(event)
    return events


def import_rows(connection: sqlite3.Connection, rows: list[dict]) -> None:
    existing = connection.execute(
        "SELECT family,name FROM qualification WHERE id=?", (QUALIFICATION_ID,)
    ).fetchone()
    if existing and tuple(existing) != ("public_certification", QUALIFICATION_NAME):
        raise ValueError("PSAT ID belongs to a different catalog entry")
    source = {
        "id": SOURCE_ID,
        "title": "2027년도 공직적격성평가(PSAT) 시험계획 공고",
        "provider": PROVIDER,
        "source_url": SOURCE_URL,
        "raw_path": str(SNAPSHOT.relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": datetime.fromtimestamp(SNAPSHOT.stat().st_mtime, KST).isoformat(timespec="seconds"),
        "source_modified_at": "2026-11-05",
        "sha256": EXPECTED_SHA256,
        "rows": len(rows),
    }
    with connection:
        upsert_source(connection, source)
        connection.execute(
            """INSERT INTO qualification
               (id,family,name,grade,managing_body,ministry,status,overview,website,source_id,source_row)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(id) DO UPDATE SET
                   family=excluded.family, name=excluded.name, grade=excluded.grade,
                   managing_body=excluded.managing_body, ministry=excluded.ministry,
                   status=excluded.status, overview=excluded.overview,
                   website=excluded.website, source_id=excluded.source_id,
                   source_row=excluded.source_row""",
            (
                QUALIFICATION_ID, "public_certification", QUALIFICATION_NAME,
                "심화 및 기본", PROVIDER, PROVIDER, "시행중",
                "2027년부터 검정시험으로 시행하는 공직 역량 평가입니다. "
                "심화 성적은 5급 공채 및 외교관후보자, 기본 성적은 7급 공채 등의 "
                "1차 시험에 활용됩니다. 2027년 응시연령은 18세 이상 "
                "(2009년 12월 31일 이전 출생자)입니다.",
                "https://gongmuwon.gosi.kr/", SOURCE_ID, 1,
            ),
        )
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, build_events(rows))
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise ValueError(f"Imported PSAT has broken foreign keys: {violations[:3]}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DATABASE)
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    rows = official_rows()
    if args.do_import:
        with sqlite3.connect(args.database, timeout=60) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            import_rows(connection, rows)
    args.audit_output.write_text(
        json.dumps({"source_url": SOURCE_URL, "source_sha256": EXPECTED_SHA256,
                    "published_on": "2026-11-05", "family": "public_certification",
                    "qualification_name": QUALIFICATION_NAME, "events": rows},
                   ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    print(json.dumps({"imported": args.do_import, "qualification_id": QUALIFICATION_ID,
                      "events": len(rows)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
