"""Import KAEIA's published December 2026 ERP written and practical exams."""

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
NOTICE = ROOT / "raw" / "private_b_kaeia_2026_special_20261125.html"
NEXT_YEAR = ROOT / "raw" / "private_b_kaeia_2027_annual_20261125.html"
AUDIT = ROOT / "audit_kaeia_erp_2026_dec.json"
SOURCE_ID = "kaeia-erp-2026-dec-special"
SOURCE_URL = "https://kaeia.or.kr/bbs/board.php?bo_table=news&wr_id=481"
NEXT_YEAR_URL = "https://kaeia.or.kr/bbs/board.php?bo_table=news&wr_id=479"
QUALIFICATION_ID = "P:2018-003772"
ISSUER = "사단법인 한국주거문화정보협회"
EXPECTED_NOTICE_SHA256 = "f1fd8f9e5993bf85d94b2caf2ec83ba8bdb5d13dd408849ffe1bb9c96b36bb15"
EXPECTED_NEXT_YEAR_SHA256 = "4587a2c23128efaf72ce0f4f6215e828f3328eae58490eb429b74b3d4e49b1cb"


def official_rows() -> list[dict]:
    raw = NOTICE.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED_NOTICE_SHA256:
        raise ValueError("KAEIA December notice changed; review before import")
    page = BeautifulSoup(raw, "html.parser")
    title = page.select_one(".view-wrap h1")
    body = page.select_one(".view-content")
    if not title or not body or title.get_text(" ", strip=True) != "2026.12.06 관리소ERP운영사 특별검정 접수안내":
        raise ValueError("KAEIA December notice title or body missing")
    text = body.get_text(" ", strip=True)
    exam = re.search(r"시험일시\s*:\s*(2026)년\s*(12)월\s*(06)일", text)
    registration = re.search(r"정기접수기간\s*:\s*11\s*월\s*(13)일.*?11월\s*(20)일", text)
    result = re.search(r"발표일시\s*:\s*(2026)년\s*(12)월\s*(24)일", text)
    if not exam or not registration or not result or "2018-003772" not in text:
        raise ValueError("KAEIA registration, exam, result, or PQI registration missing")
    schedule = body.select_one("table.__se_tbl_ext")
    if schedule is None:
        raise ValueError("KAEIA grade-by-phase table missing")
    rows = [[cell.get_text(" ", strip=True) for cell in tr.find_all("td", recursive=False)]
            for tr in schedule.select("tr")]
    if rows[0] != ["시간", "1급", "2급"]:
        raise ValueError("Unexpected KAEIA table grades")
    phase_rows = [row for row in rows if row and row[0] in ("필기", "실기")]
    if phase_rows != [
        ["필기", "오전 10:00 ~ 오전 11:00", "오전 10:00 ~ 오전 11:00"],
        ["실기", "오전 11:10 ~ 오후 12:10", "오전 11:10 ~ 오후 12:10"],
    ]:
        raise ValueError("KAEIA table stage times changed")
    parsed = []
    for grade in ("1급", "2급"):
        for phase, korean_phase, start_time in (("written", "필기", "10:00"),
                                                ("practical", "실기", "11:10")):
            parsed.append({
                "grade": grade, "phase": phase, "phase_raw": korean_phase,
                "exam_start_time": start_time, "registration_start": "2026-11-13",
                "registration_end": "2026-11-20", "exam_start": "2026-12-06",
                "result_date": "2026-12-24",
            })
    if not (date.fromisoformat(parsed[0]["registration_start"])
            < date.fromisoformat(parsed[0]["registration_end"])
            < date.fromisoformat(parsed[0]["exam_start"])
            < date.fromisoformat(parsed[0]["result_date"])):
        raise ValueError("KAEIA dates not ordered")
    return parsed


def next_year_status() -> str:
    raw = NEXT_YEAR.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED_NEXT_YEAR_SHA256:
        raise ValueError("KAEIA 2027 notice changed; review announcement")
    page = BeautifulSoup(raw, "html.parser")
    title = page.select_one(".view-wrap h1")
    body = page.select_one(".view-content")
    if (title is None or body is None
            or title.get_text(" ", strip=True) != "2027년 전체 검정일정 안내"
            or "2027년 전체 검정일정은 12월 중 홈페이지 공지사항을 통해 안내드릴 예정" not in body.get_text(" ", strip=True)):
        raise ValueError("KAEIA 2027 notice no longer states pending publication")
    return "2027 fixed dates not yet published; issuer says it will announce in December 2026"


def catalog_identity(connection: sqlite3.Connection) -> dict:
    connection.row_factory = sqlite3.Row
    found = connection.execute(
        "SELECT id,name,family,managing_body,status,registration_number "
        "FROM qualification WHERE id=?", (QUALIFICATION_ID,),
    ).fetchone()
    identity = dict(found) if found else None
    expected = {
        "id": QUALIFICATION_ID, "name": "관리소ERP운영사",
        "family": "private", "managing_body": ISSUER,
        "status": "등록완료", "registration_number": "2018-003772",
    }
    if identity != expected:
        raise ValueError(f"PQI identity changed: {identity}")
    return identity


def build_events(rows: list[dict], identity: dict) -> list[dict]:
    events = []
    for index, row in enumerate(rows, start=1):
        label = f"{row['grade']} {row['phase_raw']}"
        key = f"{row['grade'].removesuffix('급')}-{row['phase']}"
        event = empty_event(f"{SOURCE_ID}:{key}", SOURCE_ID, index,
                            f"{identity['name']} {row['grade']}", row)
        event.update(
            source_record_id=f"special-2026-12-06:{key}",
            source_record_url=SOURCE_URL,
            qualification_id=identity["id"], qualification_type="등록민간자격",
            exam_title=f"관리소ERP운영사 {label} 특별검정",
            exam_kind="특별검정", round_label="2026년 12월 특별검정",
            phase=row["phase"], phase_raw=row["phase_raw"],
            schedule_year="2026", schedule_year_basis="official_issuer_notice",
            registration_start=row["registration_start"],
            registration_end=row["registration_end"],
            online_registration_raw=f"{row['registration_start']}~{row['registration_end']}",
            online_registration_start=row["registration_start"],
            online_registration_end=row["registration_end"],
            exam_date_raw=row["exam_start"],
            exam_start=row["exam_start"], exam_end=row["exam_start"],
            exam_start_time=row["exam_start_time"],
            result_date=row["result_date"],
        )
        events.append(event)
    return events


def import_events(connection: sqlite3.Connection, events: list[dict]) -> None:
    source = {
        "id": SOURCE_ID, "title": "2026.12.06 관리소ERP운영사 특별검정 접수안내",
        "provider": ISSUER, "source_url": SOURCE_URL,
        "raw_path": str(NOTICE.relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "source_modified_at": "2026-11-10T11:30:00+09:00",
        "sha256": EXPECTED_NOTICE_SHA256, "rows": len(events),
    }
    connection.execute("PRAGMA foreign_keys = ON")
    with connection:
        upsert_source(connection, source)
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        for event in events:
            connection.execute(INSERT_EVENT, event)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    rows = official_rows()
    pending = next_year_status()
    with sqlite3.connect(args.database, timeout=30) as connection:
        identity = catalog_identity(connection)
        events = build_events(rows, identity)
        if args.do_import:
            import_events(connection, events)
    AUDIT.write_text(json.dumps({
        "qualification_id": QUALIFICATION_ID, "pqi_registration_number": "2018-003772",
        "source_url": SOURCE_URL, "source_sha256": EXPECTED_NOTICE_SHA256,
        "events": rows, "next_year_url": NEXT_YEAR_URL,
        "next_year_sha256": EXPECTED_NEXT_YEAR_SHA256,
        "next_year_status": pending,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events),
                      "exam_start": rows[0]["exam_start"]}))


if __name__ == "__main__":
    main()
