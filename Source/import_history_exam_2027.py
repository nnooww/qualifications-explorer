"""Import the National Institute of Korean History's 2027 certification exam.

This is a public certification exam, not a national technical/professional
qualification or a PQI-registered private qualification. The official notice
snapshot is pinned so a changed source cannot silently change saved dates.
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
SNAPSHOT = ROOT / "raw" / "history_exam_2027_notice.html"
AUDIT = ROOT / "audit_history_exam_2027.json"
SOURCE_URL = "https://www.historyexam.go.kr/pst/view.do?bbs=noti&pst_sno=1000030163"
EXAM_INFO_URL = "https://www.historyexam.go.kr/pageLink.do?link=examInfo"
SOURCE_ID = "history-exam-2027-notice"
QUALIFICATION_ID = "PUBLIC:history-exam"
QUALIFICATION_NAME = "한국사능력검정시험"
FAMILY = "public_certification"
PROVIDER = "국사편찬위원회"
# The issuer corrected the weekday for round 85 registration (9/6 and 9/13)
# from Tuesday to Monday. Pin the corrected official page so reruns preserve it.
EXPECTED_SHA256 = "4ce50ae44da3c14c9fe7d443771fe04d8c2f2dfdca6878454637dc2dec312d5c"
OLD_FAMILIES = "('private', 'national_professional', 'national_technical')"
NEW_FAMILIES = "('private', 'national_professional', 'national_technical', 'public_certification')"
DATE = re.compile(r"(?<!\d)(\d{1,2})\.(\d{1,2})\.\s*\(\s*([월화수목금토일])\s*\)")
WEEKDAYS = "월화수목금토일"
KST = timezone(timedelta(hours=9))


def marked_dates(value: str) -> tuple[list[str], list[dict]]:
    result = []
    conflicts = []
    for month, day, weekday in DATE.findall(value):
        parsed = date(2027, int(month), int(day))
        if WEEKDAYS[parsed.weekday()] != weekday:
            conflicts.append({
                "date": parsed.isoformat(),
                "published_weekday": weekday,
                "calendar_weekday": WEEKDAYS[parsed.weekday()],
            })
        result.append(parsed.isoformat())
    return result, conflicts


def official_rows() -> list[dict]:
    raw = SNAPSHOT.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED_SHA256:
        raise ValueError("History exam notice snapshot changed; review the official schedule")
    soup = BeautifulSoup(raw, "html.parser")
    page = soup.get_text(" ", strip=True)
    if "2027년도 한국사능력검정시험 시행 일정" not in page or "2026-11-03" not in page:
        raise ValueError("Unexpected official history exam notice")
    tables = [
        table for table in soup.find_all("table")
        if len(table.find_all("tr")) == 5
        and all(f"제 {number} 회" in table.get_text(" ", strip=True)
                for number in range(82, 87))
    ]
    if len(tables) != 1:
        raise ValueError("Expected one complete official schedule table")
    grid = [
        [cell.get_text(" ", strip=True) for cell in row.find_all(["th", "td"], recursive=False)]
        for row in tables[0].find_all("tr")
    ]
    if [len(row) for row in grid] != [6, 6, 6, 7, 6]:
        raise ValueError("Official history exam table structure changed")
    rounds = [int("".join(re.findall(r"\d+", cell))) for cell in grid[0][1:]]
    if rounds != [82, 83, 84, 85, 86]:
        raise ValueError("Expected 2027 history exam rounds 82 through 86")
    if not (grid[1][0] == "시험일" and grid[2][0] == "시험 종류"
            and "정기 접수" in grid[3][1] and "취소 좌석 접수" in grid[4][0]):
        raise ValueError("History exam schedule headings changed")
    rows = []
    for index, round_number in enumerate(rounds):
        exam, exam_conflicts = marked_dates(grid[1][index + 1])
        registration, registration_conflicts = marked_dates(grid[3][index + 2])
        cancellation, cancellation_conflicts = marked_dates(grid[4][index + 1])
        kind = re.sub(r"\s+", "", grid[2][index + 1])
        if (len(exam) != 1 or len(registration) != 2 or len(cancellation) != 2
                or kind not in {"심화", "기본/심화"}
                or exam_conflicts or cancellation_conflicts):
            raise ValueError(f"Incomplete official history exam round {round_number}")
        if not (registration[0] <= registration[1] < cancellation[0]
                <= cancellation[1] < exam[0]):
            raise ValueError(f"Impossible history exam date order in round {round_number}")
        rows.append({
            "round": round_number,
            "exam_date": exam[0],
            "exam_kind": kind.replace("/", " 및 "),
            "registration_start": None if registration_conflicts else registration[0],
            "registration_end": None if registration_conflicts else registration[1],
            "registration_weekday_conflict": registration_conflicts,
            "cancellation_registration_start": cancellation[0],
            "cancellation_registration_end": cancellation[1],
            "registration_raw": grid[3][index + 2],
            "cancellation_registration_raw": grid[4][index + 1],
            "exam_date_raw": grid[1][index + 1],
        })
    return rows


def ensure_public_family_schema(connection: sqlite3.Connection) -> bool:
    """Atomically widen the original CHECK while retaining IDs and foreign keys."""
    row = connection.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='qualification'"
    ).fetchone()
    if row is None:
        raise ValueError("Qualification catalog is missing")
    old_sql = row[0]
    if "'public_certification'" in old_sql:
        return False
    if OLD_FAMILIES not in old_sql or "CREATE TABLE qualification (" not in old_sql:
        raise ValueError("Unknown qualification schema; refusing automatic migration")
    if connection.in_transaction:
        raise ValueError("Schema migration requires a fresh transaction")
    indexes = [
        index_sql for (index_sql,) in connection.execute(
            "SELECT sql FROM sqlite_master WHERE type='index' "
            "AND tbl_name='qualification' AND sql IS NOT NULL"
        )
    ]
    previous_fk = connection.execute("PRAGMA foreign_keys").fetchone()[0]
    connection.execute("PRAGMA foreign_keys=OFF")
    try:
        connection.execute("BEGIN IMMEDIATE")
        new_sql = old_sql.replace(
            "CREATE TABLE qualification (", "CREATE TABLE qualification_new (", 1
        ).replace(OLD_FAMILIES, NEW_FAMILIES, 1)
        connection.execute(new_sql)
        connection.execute("INSERT INTO qualification_new SELECT * FROM qualification")
        connection.execute("DROP TABLE qualification")
        connection.execute("ALTER TABLE qualification_new RENAME TO qualification")
        for index_sql in indexes:
            connection.execute(index_sql)
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise ValueError(f"Foreign keys failed after migration: {violations[:3]}")
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.execute(f"PRAGMA foreign_keys={previous_fk}")
    return True


def build_events(rows: list[dict]) -> list[dict]:
    events = []
    for source_row, row in enumerate(rows, 1):
        event = empty_event(
            f"{SOURCE_ID}:{row['round']}", SOURCE_ID, source_row,
            QUALIFICATION_NAME, row,
        )
        event.update(
            source_record_id=f"notice:1000030163:round:{row['round']}",
            source_record_url=SOURCE_URL,
            qualification_id=QUALIFICATION_ID,
            qualification_type="공공 능력시험",
            exam_title=f"2027년 제{row['round']}회 한국사능력검정시험",
            exam_kind=row["exam_kind"],
            round_label=f"제{row['round']}회",
            phase="unspecified",
            phase_raw=row["exam_kind"],
            schedule_year="2027",
            schedule_year_basis="official_announcement",
            registration_start=row["registration_start"],
            registration_end=row["registration_end"],
            online_registration_raw=(
                f"정기 {row['registration_raw']}; "
                f"취소 좌석 {row['cancellation_registration_raw']}"
            ),
            online_registration_start=row["registration_start"],
            online_registration_end=row["registration_end"],
            exam_date_raw=row["exam_date_raw"],
            exam_start=row["exam_date"],
            exam_end=row["exam_date"],
        )
        events.append(event)
    return events


def import_rows(connection: sqlite3.Connection, rows: list[dict]) -> bool:
    migrated = ensure_public_family_schema(connection)
    existing = connection.execute(
        "SELECT family,name FROM qualification WHERE id=?", (QUALIFICATION_ID,)
    ).fetchone()
    if existing and tuple(existing) != (FAMILY, QUALIFICATION_NAME):
        raise ValueError("Public history exam ID belongs to a different catalog entry")
    source = {
        "id": SOURCE_ID,
        "title": "2027년도 한국사능력검정시험 시행 일정",
        "provider": PROVIDER,
        "source_url": SOURCE_URL,
        "raw_path": str(SNAPSHOT.relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": datetime.fromtimestamp(SNAPSHOT.stat().st_mtime, KST).isoformat(timespec="seconds"),
        "source_modified_at": "2026-11-03",
        "sha256": EXPECTED_SHA256,
        "rows": len(rows),
    }
    events = build_events(rows)
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        upsert_source(connection, source)
        connection.execute(
            """INSERT INTO qualification
               (id,family,name,grade,managing_body,status,overview,website,source_id,source_row)
               VALUES (?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(id) DO UPDATE SET
                   family=excluded.family, name=excluded.name, grade=excluded.grade,
                   managing_body=excluded.managing_body, status=excluded.status,
                   overview=excluded.overview, website=excluded.website,
                   source_id=excluded.source_id, source_row=excluded.source_row""",
            (
                QUALIFICATION_ID, FAMILY, QUALIFICATION_NAME, "심화 및 기본",
                PROVIDER, "시행중",
                "국사편찬위원회가 주관하는 한국사 학습 능력 인증시험입니다. "
                "2027년에는 심화 또는 기본 및 심화 시험이 공고되었습니다.",
                EXAM_INFO_URL, SOURCE_ID, 1,
            ),
        )
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, events)
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise ValueError(f"Imported history exam has broken foreign keys: {violations[:3]}")
    return migrated


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DATABASE)
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    rows = official_rows()
    migrated = False
    if args.do_import:
        with sqlite3.connect(args.database, timeout=60) as connection:
            migrated = import_rows(connection, rows)
    audit = {
        "source_url": SOURCE_URL,
        "source_sha256": EXPECTED_SHA256,
        "published_on": "2026-11-03",
        "family": FAMILY,
        "qualification_name": QUALIFICATION_NAME,
        "events": rows,
    }
    args.audit_output.write_text(
        json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps({
        "imported": args.do_import, "migrated": migrated,
        "qualification_id": QUALIFICATION_ID, "events": len(rows),
    }))


if __name__ == "__main__":
    main()
