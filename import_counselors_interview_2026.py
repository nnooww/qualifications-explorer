"""Import the published 2026 Korean Counseling Association interview date."""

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
HTML = ROOT / "raw" / "counselors_2026_main_20261125.html"
AUDIT = ROOT / "audit_counselors_interview_2026.json"
SOURCE_ID = "counselors-professional-2026-interview"
SOURCE_URL = "https://www.counselors.or.kr/portal/main?rtnMsg=nonelogin&siteLang=KR"
PQI_URL = "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=546"
EXPECTED_SHA256 = "aa987c140121a1b81189429a0c04475fe7cbb01cdf1a21028504ae6a57ee960c"
QUALIFICATION_ID = "P:2008-0420"


def official_row() -> dict:
    raw = HTML.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED_SHA256:
        raise ValueError("Official counseling source changed; review before import")
    page = BeautifulSoup(raw.decode("utf-8"), "html.parser")
    panels = [panel.get_text(" ", strip=True)
              for panel in page.select(".brand-item.qualificate")
              if "2026.11.28" in panel.get_text(" ", strip=True)]
    if len(panels) != 1:
        raise ValueError("Expected one official interview panel")
    text = panels[0]
    match = re.fullmatch(
        r"STEP 3 면접시험 접수종료 접수 : (\d{4}\.\d{2}\.\d{2}) ~ "
        r"(\d{4}\.\d{2}\.\d{2}) 시험 : (\d{4}\.\d{2}\.\d{2}) "
        r"결과 : (\d{4}\.\d{2}\.\d{2})",
        text,
    )
    if not match:
        raise ValueError(f"Official counseling panel structure changed: {text}")
    registration_start, registration_end, exam, result = (
        date.fromisoformat(value.replace(".", "-")) for value in match.groups()
    )
    if (registration_start.isoformat() != "2026-10-19"
            or registration_end.isoformat() != "2026-10-23"
            or exam.isoformat() != "2026-11-28"
            or result.isoformat() != "2026-12-07"
            or not registration_start <= registration_end < exam < result):
        raise ValueError("Official counseling dates did not match reviewed announcement")
    return {
        "registration_start": registration_start.isoformat(),
        "registration_end": registration_end.isoformat(),
        "exam_start": exam.isoformat(),
        "result_date": result.isoformat(),
        "official_text": text,
    }


def catalog_identity(connection: sqlite3.Connection) -> dict:
    connection.row_factory = sqlite3.Row
    row = connection.execute(
        "SELECT id,name,grade,managing_body,registration_number,status,family "
        "FROM qualification WHERE id=?", (QUALIFICATION_ID,),
    ).fetchone()
    identity = dict(row) if row else None
    if not identity or (identity["name"] != "전문상담사"
                        or identity["registration_number"] != "2008-0420"
                        or identity["managing_body"] != "사단법인 한국상담학회"
                        or identity["status"] != "등록완료"
                        or identity["family"] != "private"):
        raise ValueError(f"PQI identity changed: {identity}")
    return identity


def build_event(row: dict, identity: dict) -> dict:
    event = empty_event(f"{SOURCE_ID}:interview", SOURCE_ID, 1, identity["name"], row)
    event.update(
        source_record_id="2026:interview", source_record_url=SOURCE_URL,
        qualification_id=identity["id"], qualification_type="등록민간자격",
        exam_title="2026년 전문상담사 자격검정 면접시험",
        exam_kind="면접시험", round_label="2026년 면접시험",
        phase="practical_or_oral", phase_raw="면접시험",
        schedule_year="2026", schedule_year_basis="official_issuer_announcement",
        registration_start=row["registration_start"],
        registration_end=row["registration_end"],
        online_registration_raw=f"{row['registration_start']}~{row['registration_end']}",
        online_registration_start=row["registration_start"],
        online_registration_end=row["registration_end"],
        exam_date_raw=row["exam_start"],
        exam_start=row["exam_start"], exam_end=row["exam_start"],
        result_date=row["result_date"],
    )
    return event


def import_event(connection: sqlite3.Connection, event: dict) -> None:
    source = {
        "id": SOURCE_ID, "title": "2026년 한국상담학회 전문상담사 면접시험",
        "provider": "사단법인 한국상담학회", "source_url": SOURCE_URL,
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
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    row = official_row()
    with sqlite3.connect(args.database, timeout=30) as connection:
        identity = catalog_identity(connection)
        event = build_event(row, identity)
        if args.do_import:
            import_event(connection, event)
    AUDIT.write_text(json.dumps({
        "source_url": SOURCE_URL, "pqi_registration_source_url": PQI_URL,
        "source_sha256": EXPECTED_SHA256, "qualification_id": QUALIFICATION_ID,
        "event": row,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": 1,
                      "exam_start": row["exam_start"]}))


if __name__ == "__main__":
    main()
