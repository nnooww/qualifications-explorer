"""Import the 94th Hanja/Hanmun specialist exam date from its issuer.

The official training semester page states the exact 2027-02-27 test day.
It does not announce registration or result dates, so those stay empty.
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
HTML = ROOT / "raw" / "hanja_specialist_2027.html"
AUDIT = ROOT / "audit_hanja_specialist_2027.json"
SOURCE_ID = "hanja-specialist-2027-94"
SOURCE_URL = "https://m.hanja.ne.kr/f_02.html"
EXPECTED_SHA256 = "c27852ea58445b0ea503b3d86d2efcfbf9d6a9d278464e3333bd0e7442d507c0"
QUALIFICATION_ID = "P:2008-0254"
NAME = "한자.한문전문지도사"
ISSUER = "사단법인 대한민국한자교육연구회ㆍ대한검정회"
EXAM_PATTERN = re.compile(
    r"제94회\s*한자[·.]한문전문지도사시험\s*:\s*2027년\s*(\d{1,2})월\s*(\d{1,2})일\(([월화수목금토일])\)"
)
WEEKDAYS = "월화수목금토일"


def official_exam_day() -> str:
    raw = HTML.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED_SHA256:
        raise ValueError("Hanja specialist official page changed; inspect before import")
    page = BeautifulSoup(raw.decode("utf-8-sig"), "html.parser")
    if "대한검정회 모바일 홈페이지" not in page.get_text(" ", strip=True):
        raise ValueError("Unexpected Hanja specialist issuer page")
    text = page.get_text(" ", strip=True)
    matches = EXAM_PATTERN.findall(text)
    if len(matches) != 1:
        raise ValueError("Expected one 94th specialist exam date")
    month, day, weekday = matches[0]
    exam = date(2027, int(month), int(day))
    if WEEKDAYS[exam.weekday()] != weekday or exam.isoformat() != "2027-02-27":
        raise ValueError("Hanja specialist date or weekday changed")
    return exam.isoformat()


def catalog_identity(connection: sqlite3.Connection) -> dict:
    connection.row_factory = sqlite3.Row
    row = connection.execute(
        "SELECT id,name,managing_body,status,registration_number,family "
        "FROM qualification WHERE id=?", (QUALIFICATION_ID,),
    ).fetchone()
    if row is None:
        raise ValueError("Hanja specialist PQI registration missing")
    identity = dict(row)
    if identity != {
        "id": QUALIFICATION_ID, "name": NAME, "managing_body": ISSUER,
        "status": "등록완료", "registration_number": "2008-0254", "family": "private",
    }:
        raise ValueError(f"Hanja specialist PQI identity changed: {identity}")
    return identity


def build_event(day: str, identity: dict) -> dict:
    event = empty_event(
        f"{SOURCE_ID}:1", SOURCE_ID, 1, identity["name"],
        {"official_round": 94, "exam_date": day, "registration_not_announced": True},
    )
    event.update(
        source_record_id="specialist:94",
        source_record_url=SOURCE_URL,
        qualification_id=identity["id"],
        exam_title="2027년 제94회 한자 및 한문전문지도사시험",
        exam_kind="정기시험",
        round_label="제94회",
        phase="unspecified",
        phase_raw="시험",
        schedule_year="2027",
        schedule_year_basis="official_issuer_announcement",
        exam_date_raw="2027년 2월 27일(토)",
        exam_start=day,
        exam_end=day,
    )
    return event


def import_event(connection: sqlite3.Connection, event: dict) -> None:
    source = {
        "id": SOURCE_ID,
        "title": "제94회 한자 및 한문전문지도사시험 일정",
        "provider": "대한검정회",
        "source_url": SOURCE_URL,
        "raw_path": str(HTML.relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "source_modified_at": None,
        "sha256": EXPECTED_SHA256,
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
    day = official_exam_day()
    with sqlite3.connect(args.database, timeout=30) as connection:
        identity = catalog_identity(connection)
        event = build_event(day, identity)
        if args.do_import:
            import_event(connection, event)
    args.audit_output.write_text(json.dumps({
        "source_url": SOURCE_URL,
        "source_sha256": EXPECTED_SHA256,
        "qualification_id": QUALIFICATION_ID,
        "registration_number": "2008-0254",
        "exam_start": day,
        "registration_announced": False,
        "result_announced": False,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": 1, "exam_start": day}))


if __name__ == "__main__":
    main()
