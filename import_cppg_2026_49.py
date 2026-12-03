"""Import the officially announced 49th CPPG exam on 2026-12-06."""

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
HTML = ROOT / "raw" / "cppg_2026_49_notice.html"
AUDIT = ROOT / "audit_cppg_2026_49.json"
SOURCE_ID = "cppg-2026-49"
SOURCE_URL = "https://cpptest.or.kr/new/board/noticeView.php?b_idx=195"
EXPECTED_SHA256 = "fdf0a9c30845c945bff544b3aca2dce4d711b6b654ff6978a2c65f09103b0c05"
QUALIFICATION_ID = "P:2010-0516"


def official_row() -> dict:
    raw = HTML.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED_SHA256:
        raise ValueError("CPPG official notice changed; review dates before importing")
    text = BeautifulSoup(raw.decode("euc-kr"), "html.parser").get_text(" ", strip=True)
    if ("제49회 개인정보관리사 시험 공고" not in text
            or "등록번호 : 제2010-0516호" not in text):
        raise ValueError("CPPG round or registration identity is missing")
    exam = re.search(r"시험일시\s*:\s*(2026)\.(\d{1,2})\.(\d{1,2})", text)
    registration = re.search(
        r"접수기간\s*:\s*(2026)\.(\d{1,2})\.(\d{1,2})\([^)]+\)"
        r"\s*\d+시\s*~\s*(\d{1,2})\.(\d{1,2})\([^)]+\)", text
    )
    result = re.search(
        r"합격자발표\s*:\s*(2026)년\s*(\d{1,2})\s*월\s*(\d{1,2})일", text
    )
    if not exam or not registration or not result:
        raise ValueError("CPPG official date fields are missing")
    exam_day = date(*map(int, exam.groups()))
    reg_start = date(*map(int, registration.groups()[:3]))
    reg_end = date(2026, int(registration[4]), int(registration[5]))
    result_day = date(*map(int, result.groups()))
    if (exam_day.isoformat() != "2026-12-06" or exam_day.weekday() != 6
            or reg_start.isoformat() != "2026-10-07"
            or reg_end.isoformat() != "2026-11-25"
            or result_day.isoformat() != "2026-12-23"
            or not reg_start <= reg_end < exam_day < result_day):
        raise ValueError("CPPG dates differ from reviewed official notice")
    return {
        "round": 49,
        "registration_start": reg_start.isoformat(),
        "registration_end": reg_end.isoformat(),
        "exam_date": exam_day.isoformat(),
        "result_date": result_day.isoformat(),
    }


def catalog_identity(connection: sqlite3.Connection) -> dict:
    connection.row_factory = sqlite3.Row
    row = connection.execute(
        "SELECT id,name,grade,managing_body,status,registration_number,family "
        "FROM qualification WHERE id=?", (QUALIFICATION_ID,),
    ).fetchone()
    expected = {
        "id": QUALIFICATION_ID, "name": "개인정보관리사(CPPG)",
        "grade": "등급없음", "managing_body": "(사)한국씨피오포럼",
        "status": "등록완료", "registration_number": "2010-0516", "family": "private",
    }
    identity = dict(row) if row else None
    if identity != expected:
        raise ValueError(f"CPPG PQI identity changed: {identity}")
    return identity


def build_event(row: dict, identity: dict) -> dict:
    event = empty_event(f"{SOURCE_ID}:exam", SOURCE_ID, 1, identity["name"], row)
    event.update(
        source_record_id="2026:49", source_record_url=SOURCE_URL,
        qualification_id=identity["id"], qualification_type="등록민간자격",
        exam_title="제49회 개인정보관리사(CPPG) 자격시험",
        exam_kind="정기시험", round_label="제49회",
        phase="unspecified", phase_raw="자격시험",
        schedule_year="2026", schedule_year_basis="official_issuer_announcement",
        registration_start=row["registration_start"],
        registration_end=row["registration_end"],
        online_registration_raw=(
            f"{row['registration_start']}~{row['registration_end']}"
        ),
        online_registration_start=row["registration_start"],
        online_registration_end=row["registration_end"],
        exam_date_raw=row["exam_date"],
        exam_start=row["exam_date"], exam_end=row["exam_date"],
        exam_start_time="15:00", result_date=row["result_date"],
    )
    return event


def import_event(connection: sqlite3.Connection, event: dict) -> None:
    source = {
        "id": SOURCE_ID, "title": "2026년 제49회 개인정보관리사 시행 안내",
        "provider": "한국CPO포럼", "source_url": SOURCE_URL,
        "raw_path": str(HTML.relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "source_modified_at": "2026-10-06", "sha256": EXPECTED_SHA256,
        "rows": 1,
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
