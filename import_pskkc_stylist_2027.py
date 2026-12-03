"""Import the first announced 2027 companion-dog stylist written test."""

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
HTML = ROOT / "raw" / "pskkc_stylist_2027_home.html"
AUDIT = ROOT / "audit_pskkc_stylist_2027.json"
SOURCE_ID = "pskkc-stylist-2027-written-1"
SOURCE_URL = "https://pskkc.or.kr/"
IDENTITY_URL = "https://pskkc.or.kr/sub.php?menu_number=468"
EXPECTED_SHA256 = "0950e0118e49dc13a14a45b172402a3b33c07c266f5c16770d60ae3541744efe"
QUALIFICATION_ID = "P:2008-0630"


def official_row() -> dict:
    raw = HTML.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED_SHA256:
        raise ValueError("Official KKC schedule snapshot changed; recheck the date")
    page = BeautifulSoup(raw, "html.parser")
    text = page.get_text(" ", strip=True)
    if "한국애견협회" not in text or "반려견스타일리스트" not in text:
        raise ValueError("Unexpected companion-dog stylist source")
    matches = []
    for tr in page.find_all("tr"):
        cells = [cell.get_text(" ", strip=True)
                 for cell in tr.find_all(["th", "td"], recursive=False)]
        if len(cells) == 7 and cells[:2] == ["필기시험", "2027년 1회"]:
            matches.append(cells)
    if len(matches) != 1:
        raise ValueError("Expected one 2027 first-round written test")
    _, round_label, registration, payment, exam, result, status = matches[0]
    if not re.fullmatch(r"2026-12-07 09:00\s*~\s*2026-12-18 18:00", registration):
        raise ValueError(f"Unexpected registration period: {registration!r}")
    if not re.fullmatch(r"2026-12-19 09:00\s*~\s*2026-12-22 18:00", payment):
        raise ValueError(f"Unexpected payment period: {payment!r}")
    if (exam, result, status) != ("2027-01-09", "2027-01-15", "오픈예정"):
        raise ValueError("Unexpected official written exam date or status")
    if date.fromisoformat(exam).weekday() != 5:
        raise ValueError("Published Saturday date disagrees with calendar")
    return {
        "round": round_label, "phase": "written",
        "registration_start": "2026-12-07", "registration_end": "2026-12-18",
        "payment_start": "2026-12-19", "payment_end": "2026-12-22",
        "exam_date": exam, "result_date": result,
        "registration_status_at_source": status,
    }


def catalog_identity(connection: sqlite3.Connection) -> dict:
    connection.row_factory = sqlite3.Row
    row = connection.execute(
        "SELECT id,name,family,managing_body,status,registration_number,accredited "
        "FROM qualification WHERE id=?", (QUALIFICATION_ID,),
    ).fetchone()
    if row is None:
        raise ValueError("Companion-dog stylist PQI registration missing")
    identity = dict(row)
    if identity != {
        "id": QUALIFICATION_ID, "name": "반려견스타일리스트",
        "family": "private", "managing_body": "(사)한국애견협회",
        "status": "등록완료", "registration_number": "2008-0630",
        "accredited": "부분공인",
    }:
        raise ValueError(f"PQI identity changed: {identity}")
    return identity


def build_event(row: dict, identity: dict) -> dict:
    event = empty_event(f"{SOURCE_ID}:1", SOURCE_ID, 1, identity["name"], row)
    event.update(
        source_record_id="2027:1:written", source_record_url=SOURCE_URL,
        qualification_id=QUALIFICATION_ID,
        qualification_type="등록민간자격",
        exam_title="2027년 1회 반려견스타일리스트 필기시험",
        exam_kind="정기시험", round_label="2027년 1회",
        phase="written", phase_raw="필기시험",
        schedule_year="2027", schedule_year_basis="official_issuer_schedule",
        registration_start=row["registration_start"],
        registration_end=row["registration_end"],
        online_registration_raw=(
            f"{row['registration_start']} 09:00~{row['registration_end']} 18:00"
        ),
        online_registration_start=row["registration_start"],
        online_registration_end=row["registration_end"],
        exam_date_raw=row["exam_date"],
        exam_start=row["exam_date"], exam_end=row["exam_date"],
        result_date=row["result_date"],
    )
    return event


def import_event(connection: sqlite3.Connection, event: dict) -> None:
    source = {
        "id": SOURCE_ID,
        "title": "한국애견협회 2027년 1회 반려견스타일리스트 필기시험 일정",
        "provider": "한국애견협회", "source_url": SOURCE_URL,
        "raw_path": str(HTML.relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "source_modified_at": None,
        "sha256": EXPECTED_SHA256, "rows": 1,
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
        "source_url": SOURCE_URL,
        "official_registration_identity_url": IDENTITY_URL,
        "source_sha256": EXPECTED_SHA256,
        "qualification_id": QUALIFICATION_ID,
        "partial_accreditation": True,
        "row": row,
        "note": "The next practical test was not stated in this source.",
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": 1}))


if __name__ == "__main__":
    main()
