"""Import the final 2026 Daehan Hanja Proficiency exam from its official page."""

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
HTML = ROOT / "raw" / "hanja_daehan_2026_info01.html"
AUDIT = ROOT / "audit_hanja_daehan_2026_fall.json"
SOURCE_ID = "hanja-daehan-2026-fall"
SOURCE_URL = "https://www.hanja.ne.kr/apply/info01.asp"
EXPECTED_SHA256 = "222a78ba065dca04e5715fe1ca069e158cee3ff25879ad674f4deac6dc990486"
QUALIFICATION_ID = "P:2008-0255"


def official_row() -> dict:
    raw = HTML.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED_SHA256:
        raise ValueError("Official Daehan Hanja page changed; review before importing")
    page = BeautifulSoup(raw, "html.parser")
    rows = [tr.get_text(" ", strip=True) for tr in page.find_all("tr")
            if tr.get_text(" ", strip=True).startswith("제113회")]
    if len(rows) != 1:
        raise ValueError("Expected one 113th examination row")
    text = rows[0]
    pattern = (r"제113회\s+(\d{2})\.(\d{2})\(토\)\s+8급\s*~\s*대사범"
               r"\s+오후\s*1:40\s+(\d{2})\.(\d{2})\(월\)\s*~\s*"
               r"(\d{2})\.(\d{2})\(금\)\s+(\d{2})\.(\d{2})\(월\)")
    match = re.search(pattern, text)
    if not match:
        raise ValueError(f"113th examination fields changed: {text}")
    exam = date(2026, int(match[1]), int(match[2]))
    registration_start = date(2026, int(match[3]), int(match[4]))
    registration_end = date(2026, int(match[5]), int(match[6]))
    result = date(2026, int(match[7]), int(match[8]))
    if (exam.isoformat() != "2026-11-28" or result.isoformat() != "2026-12-21"
            or not registration_start < registration_end < exam < result):
        raise ValueError("Reviewed 113th dates do not match official source")
    return {
        "round": 113, "exam_date": exam.isoformat(),
        "registration_start": registration_start.isoformat(),
        "registration_end": registration_end.isoformat(),
        "result_date": result.isoformat(),
        "grades": "8급~대사범", "admission_time": "13:40", "exam_start_time": "14:00",
    }


def catalog_identity(connection: sqlite3.Connection) -> dict:
    connection.row_factory = sqlite3.Row
    row = connection.execute(
        "SELECT id,name,managing_body,status,registration_number,family "
        "FROM qualification WHERE id=?", (QUALIFICATION_ID,),
    ).fetchone()
    if row is None:
        raise ValueError("PQI registration missing")
    identity = dict(row)
    if (identity["id"] != QUALIFICATION_ID or identity["name"] != "한자급수자격검정"
            or "대한검정회" not in identity["managing_body"]
            or identity["status"] != "등록완료"
            or identity["registration_number"] != "2008-0255"
            or identity["family"] != "private"):
        raise ValueError(f"PQI identity changed: {identity}")
    return identity


def build_event(row: dict, identity: dict) -> dict:
    event = empty_event(f"{SOURCE_ID}:113", SOURCE_ID, 1, identity["name"], row)
    event.update(
        source_record_id="2026:113", source_record_url=SOURCE_URL,
        qualification_id=identity["id"], qualification_type="등록민간자격",
        exam_title="제113회 한자급수자격검정시험", exam_kind="정기시험",
        round_label="제113회", phase="written", phase_raw="필기시험",
        schedule_year="2026", schedule_year_basis="official_issuer_announcement",
        registration_start=row["registration_start"],
        registration_end=row["registration_end"],
        online_registration_raw=f"{row['registration_start']}~{row['registration_end']}",
        online_registration_start=row["registration_start"],
        online_registration_end=row["registration_end"],
        exam_date_raw=row["exam_date"], exam_start=row["exam_date"],
        exam_end=row["exam_date"], exam_start_time=row["exam_start_time"],
        result_date=row["result_date"],
    )
    return event


def import_event(connection: sqlite3.Connection, event: dict) -> None:
    source = {
        "id": SOURCE_ID, "title": "2026년도 한자급수자격검정시험 시행일정",
        "provider": "대한검정회", "source_url": SOURCE_URL,
        "raw_path": str(HTML.relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "source_modified_at": None, "sha256": EXPECTED_SHA256, "rows": 1,
    }
    connection.execute("PRAGMA foreign_keys = ON")
    with connection:
        upsert_source(connection, source)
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
    print(json.dumps({"imported": args.do_import, "events": 1,
                      "exam_start": row["exam_date"]}))


if __name__ == "__main__":
    main()
