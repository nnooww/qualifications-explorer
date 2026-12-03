"""Import the Korean 2027 TOPIK dates from the education ministry notice.

The pinned HTML preview is an official notice, rather than a periodically
changing timetable. Only the Republic of Korea exam-date column is imported;
overseas dates and overseas registration windows vary by local organizer.
Run with --import after building the catalog and exam_event tables.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "catalog.sqlite3"
SNAPSHOT = ROOT / "raw" / "topik_2027_notice.html"
AUDIT = ROOT / "audit_topik_2027.json"
SOURCE_URL = "https://www.niied.go.kr/web/main/nid/niied_board/5912"
PREVIEW_URL = "https://www.niied.go.kr/convert/preview/1794882279397/index.html"
EXAM_INFO_URL = "https://www.niied.go.kr/web/niied/contents/niied_topik"
SOURCE_ID = "topik-2027-notice"
QUALIFICATION_ID = "PUBLIC:topik"
QUALIFICATION_NAME = "한국어능력시험(TOPIK)"
FAMILY = "public_certification"
PROVIDER = "국립국제교육원"
EXPECTED_SHA256 = "32299f6b7ff29839f7bd6b3d1ff46bb1caa7fa1d8f0189218cb38d07437d72d5"
KST = timezone(timedelta(hours=9))
WEEKDAYS = "월화수목금토일"
DATE_PART = re.compile(r"(?:(?:[’']?(\d{2})\.)?)(\d{1,2})\.(\d{1,2})\.\(([월화수목금토일])\)")
ROUND = re.compile(r"제(\d+)회")


def _date_parts(value: str, *, initial_year: int = 2027) -> list[str]:
    year = initial_year
    result = []
    for abbreviated_year, month, day, weekday in DATE_PART.findall(value):
        if abbreviated_year:
            year = 2000 + int(abbreviated_year)
        actual = date(year, int(month), int(day))
        if WEEKDAYS[actual.weekday()] != weekday:
            raise ValueError(f"TOPIK source weekday disagrees with date: {value}")
        result.append(actual.isoformat())
    return result


def official_rows() -> list[dict]:
    raw = SNAPSHOT.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED_SHA256:
        raise ValueError("TOPIK notice snapshot changed; review the official schedule")
    soup = BeautifulSoup(raw.decode("utf-8"), "html.parser")
    text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))
    if "2027년 한국어능력시험" not in text or "2026년 11월 6일" not in text:
        raise ValueError("Unexpected TOPIK official notice")
    tables = [
        table for table in soup.find_all("table")
        if len(table.find_all("tr")) == 17
        and "TOPIK" in table.get_text(" ", strip=True)
    ]
    if len(tables) != 1:
        raise ValueError("Expected one complete TOPIK schedule table")
    grid = [
        [cell.get_text(" ", strip=True) for cell in tr.find_all(["th", "td"], recursive=False)]
        for tr in tables[0].find_all("tr")
    ]
    if (grid[0][:3] != ["구분", "회차", "원서 접수기간 (대한민국 기준)"]
            or grid[1][0] != "대한민국"
            or [len(row) for row in grid[2:]] != [8, 7, 7, 7, 7, 7,
                                                   8, 7, 7, 7, 7, 7,
                                                   8, 7, 7]):
        raise ValueError("TOPIK schedule column structure changed")
    groups = [("PBT", 110, 6), ("IBT", 17, 6), ("말하기", 13, 3)]
    rows = []
    index = 2
    for mode, first_round, count in groups:
        for offset in range(count):
            cells = grid[index]
            if offset == 0:
                label = cells.pop(0)
                if mode not in label:
                    raise ValueError(f"Unexpected TOPIK group: {label}")
            match = ROUND.fullmatch(cells[0])
            round_number = int(match.group(1)) if match else None
            if round_number != first_round + offset:
                raise ValueError("TOPIK rounds changed")
            registration = _date_parts(cells[1])
            korea_exam = _date_parts(cells[2])
            result = _date_parts(cells[-1])
            if (len(registration) != 2 or len(korea_exam) != 1 or len(result) != 1
                    or not registration[0] <= registration[1] < korea_exam[0] < result[0]):
                raise ValueError(f"Invalid TOPIK dates for {mode} round {round_number}")
            rows.append({
                "mode": mode,
                "round": round_number,
                "registration_start": registration[0],
                "registration_end": registration[1],
                "exam_date": korea_exam[0],
                "result_date": result[0],
                "registration_raw": cells[1],
                "exam_date_raw": cells[2],
                "result_date_raw": cells[-1],
                "scope": "대한민국",
            })
            index += 1
    if len(rows) != 15 or index != 17:
        raise ValueError("TOPIK schedule is incomplete")
    return rows


def build_events(rows: list[dict]) -> list[dict]:
    events = []
    for line, row in enumerate(rows, 1):
        mode = row["mode"]
        number = row["round"]
        event = empty_event(
            f"{SOURCE_ID}:{mode}:{number}", SOURCE_ID, line,
            QUALIFICATION_NAME, row,
        )
        event.update(
            source_record_id=f"topik:2027:{mode}:{number}:KR",
            source_record_url=PREVIEW_URL,
            qualification_id=QUALIFICATION_ID,
            qualification_type="공공 능력시험",
            exam_title=f"2027년 제{number}회 TOPIK {mode}",
            exam_kind=f"TOPIK {mode}",
            round_label=f"제{number}회, 국내, {mode}",
            phase="unspecified",
            phase_raw=mode,
            schedule_year="2027",
            schedule_year_basis="official_announcement",
            registration_start=row["registration_start"],
            registration_end=row["registration_end"],
            exam_date_raw=row["exam_date_raw"],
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
    if existing and tuple(existing) != (FAMILY, QUALIFICATION_NAME):
        raise ValueError("Public TOPIK ID belongs to a different catalog entry")
    source = {
        "id": SOURCE_ID,
        "title": "2027년 한국어능력시험(TOPIK) 시행계획 공고",
        "provider": PROVIDER,
        "source_url": SOURCE_URL,
        "raw_path": str(SNAPSHOT.relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": datetime.fromtimestamp(SNAPSHOT.stat().st_mtime, KST).isoformat(timespec="seconds"),
        "source_modified_at": "2026-11-06",
        "sha256": EXPECTED_SHA256,
        "rows": len(rows),
    }
    connection.execute("PRAGMA foreign_keys=ON")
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
                QUALIFICATION_ID, FAMILY, QUALIFICATION_NAME,
                "TOPIK I, II 및 말하기", PROVIDER, "교육부", "시행중",
                "한국어가 모국어가 아닌 외국인 및 재외동포의 한국어 사용 능력을 "
                "평가합니다. 국내 대학 유학과 취업 등에 성적을 활용할 수 있습니다. "
                "표시된 시험일은 대한민국 시행 날짜입니다.",
                EXAM_INFO_URL, SOURCE_ID, 1,
            ),
        )
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, build_events(rows))
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise ValueError(f"Imported TOPIK has broken foreign keys: {violations[:3]}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DATABASE)
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    rows = official_rows()
    if args.do_import:
        with sqlite3.connect(args.database, timeout=60) as connection:
            import_rows(connection, rows)
    audit = {
        "source_url": SOURCE_URL,
        "preview_url": PREVIEW_URL,
        "source_sha256": EXPECTED_SHA256,
        "published_on": "2026-11-06",
        "family": FAMILY,
        "qualification_name": QUALIFICATION_NAME,
        "events": rows,
    }
    args.audit_output.write_text(
        json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps({
        "imported": args.do_import,
        "qualification_id": QUALIFICATION_ID,
        "events": len(rows),
    }))


if __name__ == "__main__":
    main()
