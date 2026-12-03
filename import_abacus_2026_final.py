"""Import the final 2026 Korean Abacus Association qualification exam."""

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
HTML = ROOT / "raw" / "abacus_2026_test.html"
AUDIT = ROOT / "audit_abacus_2026_final.json"
SOURCE_ID = "abacus-2026-final"
SOURCE_URL = "http://www.abacus.or.kr/sub/test.php"
EXPECTED_SHA256 = "135a62f66c8e7865ef74c9eb18ab2dedc7311de1bbb514da214f71caf0a55121"
QUALIFICATION_ID = "P:2009-0020"


def official_row() -> dict:
    raw = HTML.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED_SHA256:
        raise ValueError("Official abacus timetable changed; review before importing")
    page = BeautifulSoup(raw, "html.parser")
    tables = [table for table in page.select("table")
              if "194회" in table.get_text(" ", strip=True)
              and "시험일시" in table.get_text(" ", strip=True)]
    if len(tables) != 1:
        raise ValueError("Expected one official 2026 abacus annual timetable")
    matching = [tr for tr in tables[0].select("tr")
                if tr.get_text(" ", strip=True).startswith("194회")]
    if len(matching) != 1:
        raise ValueError("Expected one 194th final examination row")
    cells = [cell.get_text(" ", strip=True) for cell in matching[0].find_all(["th", "td"])]
    if len(cells) != 4:
        raise ValueError("Final abacus timetable columns changed")
    def parse(text: str, *, result_year: int = 2026) -> str:
        hit = re.search(r"(\d{1,2})월(\d{1,2})일", text)
        if not hit:
            raise ValueError(f"Unrecognized official abacus date: {text}")
        return date(result_year, int(hit[1]), int(hit[2])).isoformat()
    registration = re.findall(r"\d{1,2}월\d{1,2}일", cells[2])
    if len(registration) != 2:
        raise ValueError("Expected abacus registration start and end")
    row = {
        "round": 194, "exam_date": parse(cells[1]),
        "registration_start": parse(registration[0]),
        "registration_end": parse(registration[1]),
        "result_date": parse(cells[3], result_year=2027),
    }
    if row != {"round": 194, "exam_date": "2026-12-20",
               "registration_start": "2026-12-07", "registration_end": "2026-12-18",
               "result_date": "2027-01-08"}:
        raise ValueError("Reviewed final abacus dates changed")
    return row


def catalog_identity(connection: sqlite3.Connection) -> dict:
    connection.row_factory = sqlite3.Row
    row = connection.execute(
        "SELECT id,name,managing_body,status,registration_number,family "
        "FROM qualification WHERE id=?", (QUALIFICATION_ID,),
    ).fetchone()
    if row is None:
        raise ValueError("PQI abacus qualification registration missing")
    identity = dict(row)
    if (identity["name"] != "주산과암산"
            or identity["managing_body"] != "(사)한국주산협회"
            or identity["status"] != "등록완료" or identity["family"] != "private"
            or identity["registration_number"] != "2009-0020"):
        raise ValueError(f"PQI abacus identity changed: {identity}")
    return identity


def build_event(row: dict, identity: dict) -> dict:
    event = empty_event(f"{SOURCE_ID}:194", SOURCE_ID, 1, identity["name"], row)
    event.update(
        source_record_id="2026:194", source_record_url=SOURCE_URL,
        qualification_id=identity["id"], qualification_type="등록민간자격",
        exam_title="제194회 주산과암산 검정시험", exam_kind="월례 검정시험",
        round_label="제194회", phase="unspecified", phase_raw="검정시험",
        schedule_year="2026", schedule_year_basis="official_issuer_annual_timetable",
        registration_start=row["registration_start"], registration_end=row["registration_end"],
        online_registration_raw=f"{row['registration_start']}~{row['registration_end']}",
        online_registration_start=row["registration_start"],
        online_registration_end=row["registration_end"],
        exam_date_raw=row["exam_date"], exam_start=row["exam_date"], exam_end=row["exam_date"],
        result_date=row["result_date"],
    )
    return event


def import_event(connection: sqlite3.Connection, event: dict) -> None:
    connection.execute("PRAGMA foreign_keys = ON")
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID, "title": "2026년 한국주산협회 검정시험 연간계획",
            "provider": "(사)한국주산협회", "source_url": SOURCE_URL,
            "raw_path": str(HTML.relative_to(ROOT)).replace("\\", "/"),
            "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
            "source_modified_at": None, "sha256": EXPECTED_SHA256, "rows": 1,
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.execute(INSERT_EVENT, event)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    row = official_row()
    with sqlite3.connect(args.database, timeout=30) as connection:
        identity = catalog_identity(connection)
        event = build_event(row, identity)
        if args.do_import:
            import_event(connection, event)
    args.audit_output.write_text(json.dumps({
        "source_url": SOURCE_URL, "source_sha256": EXPECTED_SHA256,
        "qualification_id": QUALIFICATION_ID, "event": row,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": 1}))


if __name__ == "__main__":
    main()
