"""Import the final announced 2026 Korcham Trade English examination day."""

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
HTML = ROOT / "raw" / "korcham_2026_trade_english_notice.html"
AUDIT = ROOT / "audit_korcham_trade_2026_fall.json"
SOURCE_ID = "korcham-trade-2026-fall"
SOURCE_URL = "https://license.korcham.net/customer/noticeview.do?num=254626&pg=1"
EXPECTED_SHA256 = "de5db8e5f2be6da9ae281abd770fc5bde2c2cda094b52de08c195381ea2dc52b"
QUALIFICATION_ID = "P:2008-0218"


def official_row() -> dict:
    raw = HTML.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED_SHA256:
        raise ValueError("Official Korcham notice changed; review before importing")
    page = BeautifulSoup(raw, "html.parser")
    text = page.get_text(" ", strip=True)
    if not re.search(r"2026\s*년\s*무역영어\s*,\s*비서\s*,\s*전산회계운용사", text):
        raise ValueError("Trade English scope missing from official notice")
    rows = [tr.get_text(" ", strip=True) for tr in page.find_all("tr")
            if len(tr.get_text(" ", strip=True)) < 100]
    matched = [row for row in rows
               if re.search(r"15\s*회\s*11\s*월\s*29\s*일\s*일요일", row)]
    if len(matched) != 1:
        raise ValueError("Expected exactly one official 15th examination row")
    if date(2026, 11, 29).weekday() != 6:
        raise ValueError("Official weekday conflicts with 2026 date")
    return {"round": 15, "exam_date": "2026-11-29",
            "regional_caveat": "지역별 시험장 상황에 따라 개설 여부와 접수 일정이 다름"}


def catalog_identity(connection: sqlite3.Connection) -> dict:
    connection.row_factory = sqlite3.Row
    found = connection.execute(
        "SELECT id,name,managing_body,status,registration_number,family "
        "FROM qualification WHERE id=?", (QUALIFICATION_ID,),
    ).fetchone()
    if found is None:
        raise ValueError("Korcham PQI registration missing")
    identity = dict(found)
    expected = {"id": QUALIFICATION_ID, "name": "무역영어",
                "managing_body": "대한상공회의소", "status": "등록완료",
                "registration_number": "2008-0218", "family": "private"}
    if identity != expected:
        raise ValueError(f"Korcham PQI identity changed: {identity}")
    return identity


def build_event(row: dict, identity: dict) -> dict:
    event = empty_event(f"{SOURCE_ID}:15", SOURCE_ID, 1, identity["name"], row)
    event.update(
        source_record_id="2026:15:trade-english", source_record_url=SOURCE_URL,
        qualification_id=identity["id"], qualification_type="등록민간자격",
        exam_title="2026년 무역영어 15회 필기시험", exam_kind="상시시험 지정일",
        round_label="15회", phase="written", phase_raw="필기",
        schedule_year="2026", schedule_year_basis="official_issuer_announcement",
        exam_date_raw=row["exam_date"], exam_start=row["exam_date"],
        exam_end=row["exam_date"],
    )
    return event


def import_event(connection: sqlite3.Connection, event: dict) -> None:
    source = {
        "id": SOURCE_ID, "title": "2026년 무역영어 등 필기시험 일정 안내",
        "provider": "대한상공회의소 자격평가사업단", "source_url": SOURCE_URL,
        "raw_path": str(HTML.relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "source_modified_at": "2025-12-24", "sha256": EXPECTED_SHA256, "rows": 1,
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
        "qualification_id": QUALIFICATION_ID, "regional_caveat": row["regional_caveat"],
        "event": row,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": 1,
                      "exam_start": row["exam_date"]}))


if __name__ == "__main__":
    main()
