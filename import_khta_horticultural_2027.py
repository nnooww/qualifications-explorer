"""Import the published 2027 Korean Horticultural Therapy Association exam."""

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
HTML = ROOT / "raw" / "khta_55_2027_20261125.html"
AUDIT = ROOT / "audit_khta_horticultural_2027.json"
SOURCE_ID = "khta-horticultural-2027-55"
SOURCE_URL = "https://www.khta.or.kr/yc5/bbs/board.php?bo_table=notice&wr_id=27019"
EXPECTED_SHA256 = "86ab1953227eb5e549c0defcc906246f4273b30b433c4bb7451d82292b02a0d5"
QUALIFICATION_ID = "P:2008-0243"


def official_row() -> dict:
    raw = HTML.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED_SHA256:
        raise ValueError("Official horticultural therapy source changed; review before import")
    page = BeautifulSoup(raw.decode("utf-8"), "html.parser")
    title = page.select_one("#bo_v_title")
    body = page.select_one("#bo_v_con")
    if not title or "2027년 제55회 복지원예사 자격시험 시행 공고" not in title.get_text(" ", strip=True) or not body:
        raise ValueError("Expected official 55th exam announcement")
    text = body.get_text(" ", strip=True)
    if not re.search(r"자\s*격\s*명\s*:\s*복지원예사\(등록민간자격\)", text):
        raise ValueError("Announcement qualification name does not match")
    if not re.search(r"등록번호\s*:\s*제2008-0243", text):
        raise ValueError("Announcement registration number does not match")
    if not re.search(r"자격발급기관\s*:\s*사\)한국원예치료복지협회", text):
        raise ValueError("Announcement issuer does not match")
    exam_match = re.search(r"시험일시\s*:\s*(2027년\s*1월\s*9일)\(토\)\s*(13:30)\s*~\s*14:50", text)
    registration_match = re.search(r"접수기간\s*:\s*(2026년\s*11월\s*24일)\(화\)\s*10:00\s*부터\s*(11월\s*30일)\(월\)\s*17:00\s*까지", text)
    result_match = re.search(r"합격자\s*발표\s*:\s*(2027년\s*1월\s*15일)\(금\)", text)
    if not exam_match or not registration_match or not result_match:
        raise ValueError("Official date or registration text changed")
    def iso(value: str, year: int | None = None) -> str:
        compact = re.sub(r"\s+", "", value)
        match = re.fullmatch(r"(?:(\d{4})년)?(\d{1,2})월(\d{1,2})일", compact)
        if not match:
            raise ValueError(f"Invalid date: {value}")
        return date(int(match.group(1) or year), int(match.group(2)), int(match.group(3))).isoformat()
    row = {
        "registration_start": iso(registration_match.group(1)),
        "registration_end": iso(registration_match.group(2), 2026),
        "exam_start": iso(exam_match.group(1)),
        "exam_start_time": exam_match.group(2),
        "result_date": iso(result_match.group(1)),
        "exam_location": "서울교육대학교",
    }
    if row != {
        "registration_start": "2026-11-24", "registration_end": "2026-11-30",
        "exam_start": "2027-01-09", "exam_start_time": "13:30",
        "result_date": "2027-01-15", "exam_location": "서울교육대학교",
    }:
        raise ValueError("Official dates did not match reviewed announcement")
    return row


def catalog_identity(connection: sqlite3.Connection) -> dict:
    connection.row_factory = sqlite3.Row
    row = connection.execute(
        "SELECT id,name,grade,managing_body,registration_number,status,family "
        "FROM qualification WHERE id=?", (QUALIFICATION_ID,),
    ).fetchone()
    identity = dict(row) if row else None
    if not identity or (identity["name"] != "복지원예사"
                        or identity["registration_number"] != "2008-0243"
                        or identity["managing_body"] != "(사)한국원예치료복지협회"
                        or identity["status"] != "등록완료"
                        or identity["family"] != "private"):
        raise ValueError(f"PQI identity changed: {identity}")
    return identity


def build_event(row: dict, identity: dict) -> dict:
    event = empty_event(f"{SOURCE_ID}:exam", SOURCE_ID, 1, identity["name"], row)
    event.update(
        source_record_id="2027:55", source_record_url=SOURCE_URL,
        qualification_id=identity["id"], qualification_type="등록민간자격",
        exam_title="2027년 제55회 복지원예사 자격시험",
        exam_kind="자격시험", round_label="제55회",
        phase="unspecified", phase_raw="자격시험",
        schedule_year="2027", schedule_year_basis="official_issuer_announcement",
        registration_start=row["registration_start"],
        registration_end=row["registration_end"],
        online_registration_raw=f"{row['registration_start']}~{row['registration_end']}",
        online_registration_start=row["registration_start"],
        online_registration_end=row["registration_end"],
        exam_date_raw=row["exam_start"],
        exam_start=row["exam_start"], exam_end=row["exam_start"],
        exam_start_time=row["exam_start_time"], exam_location=row["exam_location"],
        result_date=row["result_date"],
    )
    return event


def import_event(connection: sqlite3.Connection, event: dict) -> None:
    source = {
        "id": SOURCE_ID, "title": "2027년 제55회 복지원예사 자격시험 시행 공고",
        "provider": "(사)한국원예치료복지협회", "source_url": SOURCE_URL,
        "raw_path": str(HTML.relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "source_modified_at": "2026-10-27", "sha256": EXPECTED_SHA256, "rows": 1,
    }
    connection.execute("PRAGMA foreign_keys = ON")
    with connection:
        upsert_source(connection, source)
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.execute(INSERT_EVENT, event)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    row = official_row()
    with sqlite3.connect(args.database, timeout=30) as connection:
        identity = catalog_identity(connection)
        event = build_event(row, identity)
        if args.do_import:
            import_event(connection, event)
    AUDIT.write_text(json.dumps({
        "source_url": SOURCE_URL, "source_sha256": EXPECTED_SHA256,
        "qualification_id": QUALIFICATION_ID, "event": row,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": 1,
                      "exam_start": row["exam_start"]}))


if __name__ == "__main__":
    main()
