"""Prepare KAEIA's 2027-01-10 ERP exam; result day is misprinted in notice.

The default invocation audits only. Use --import only after reviewing the audit.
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
NOTICE = ROOT / "raw" / "kaeia_erp_2027_round50_20261206_child.html"
AUDIT = ROOT / "audit_kaeia_erp_2027_round50_20261206_child.json"
SOURCE_ID = "kaeia-erp-2027-round50"
SOURCE_URL = "https://kaeia.or.kr/bbs/board.php?bo_table=news&wr_id=487"
PQI_URL = "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=57189"
QUALIFICATION_ID = "P:2018-003772"
ISSUER = "사단법인 한국주거문화정보협회"
EXPECTED_SHA256 = "56286c5e76fbc6b9950fefa7b8dd71e3f691e82d9bc834226c104edb1b628ab9"
EXPECTED_EXAM = "2027-01-10"
EXPECTED_REGISTRATION_START = "2026-12-01"
EXPECTED_REGISTRATION_END = "2026-12-10"
OFFICIAL_RESULT_RAW = "2026년 1월 22일 오후 4시 이후"


def official_rows() -> list[dict]:
    raw = NOTICE.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED_SHA256:
        raise ValueError("KAEIA source bytes changed; review before import")
    page = BeautifulSoup(raw, "html.parser")
    title = page.select_one(".view-wrap h1")
    body = page.select_one(".view-content")
    if not title or not body or title.get_text(" ", strip=True) != "2027.1.10 관리소ERP운영사 50회 정기검정 접수안내":
        raise ValueError("Wrong KAEIA notice")
    text = body.get_text(" ", strip=True)
    if not re.search(r"시험일시\s*:\s*2027년\s*1월\s*10일", text):
        raise ValueError("2027-01-10 examination day missing")
    if not re.search(r"정기접수기간\s*:\s*12\s*월\s*1일\s*오후\s*4시\s*~\s*12월\s*10일\s*오후\s*4시", text):
        raise ValueError("Regular application window changed")
    if not re.search(r"추가접수기간\s*:\s*12월\s*11일\s*오전\s*10시\s*~\s*12월\s*14일\s*오후\s*4시", text):
        raise ValueError("Conditional extra application window changed")
    if OFFICIAL_RESULT_RAW not in text:
        raise ValueError("Official result-date typo changed; review correction")
    if "등록번호 2018-003772" not in text or "(사)한국주거문화정보협회" not in text:
        raise ValueError("PQI registration or issuer missing")
    if not (date.fromisoformat(EXPECTED_REGISTRATION_START)
            <= date.fromisoformat(EXPECTED_REGISTRATION_END)
            < date.fromisoformat(EXPECTED_EXAM)):
        raise ValueError("Impossible KAEIA date order")
    table = next((t for t in body.select("table") if "필기" in t.get_text() and "실기" in t.get_text()), None)
    if table is None:
        raise ValueError("KAEIA grade and stage table missing")
    grid = [[c.get_text(" ", strip=True) for c in tr.find_all("td", recursive=False)]
            for tr in table.select("tr")]
    if grid[0] != ["시간", "1급", "2급"]:
        raise ValueError("Unexpected grades in KAEIA timetable")
    stages = [row for row in grid if row and row[0] in {"필기", "실기"}]
    if len(stages) != 2 or any(len(row) != 3 for row in stages):
        raise ValueError("Unexpected KAEIA stage timetable")
    if not all("오전 9:30" in cell for cell in stages[0][1:]):
        raise ValueError("Written stage time changed")
    if not all("오전 10:40" in cell for cell in stages[1][1:]):
        raise ValueError("Practical stage time changed")
    rows = []
    for grade in ("1급", "2급"):
        for phase, phase_raw, start_time in (("written", "필기", "09:30"),
                                             ("practical", "실기", "10:40")):
            rows.append({
                "grade": grade,
                "phase": phase,
                "phase_raw": phase_raw,
                "exam_start_time": start_time,
                "registration_start": EXPECTED_REGISTRATION_START,
                "registration_end": EXPECTED_REGISTRATION_END,
                "exam_start": EXPECTED_EXAM,
                "result_date": None,
            })
    return rows


def catalog_identity(connection: sqlite3.Connection) -> dict:
    connection.row_factory = sqlite3.Row
    row = connection.execute(
        "SELECT id,name,family,managing_body,status,registration_number "
        "FROM qualification WHERE id=?", (QUALIFICATION_ID,),
    ).fetchone()
    expected = {
        "id": QUALIFICATION_ID,
        "name": "관리소ERP운영사",
        "family": "private",
        "managing_body": ISSUER,
        "status": "등록완료",
        "registration_number": "2018-003772",
    }
    if row is None or dict(row) != expected:
        raise ValueError(f"KAEIA PQI identity changed: {dict(row) if row else None}")
    evidence = connection.execute(
        "SELECT period_year,highest_grade_reported_count,detail_url "
        "FROM private_acquisition_evidence WHERE qualification_id=? ORDER BY period_year DESC LIMIT 1",
        (QUALIFICATION_ID,),
    ).fetchone()
    if (evidence is None or evidence["period_year"] != 2025
            or evidence["highest_grade_reported_count"] < 1001
            or evidence["detail_url"] != PQI_URL):
        raise ValueError("Official one-grade acquisition count does not establish threshold")
    return expected


def build_events(rows: list[dict], identity: dict) -> list[dict]:
    result = []
    for index, row in enumerate(rows, 1):
        key = f"{row['grade'].removesuffix('급')}-{row['phase']}"
        event = empty_event(f"{SOURCE_ID}:{key}", SOURCE_ID, index,
                            f"관리소ERP운영사 {row['grade']}",
                            {**row, "official_result_raw": OFFICIAL_RESULT_RAW,
                             "result_note": "Notice prints a date before exam; corrected day unverified."})
        event.update(
            source_record_id=f"round50:{key}",
            source_record_url=SOURCE_URL,
            qualification_id=identity["id"], qualification_type="등록민간자격",
            exam_title=f"관리소ERP운영사 제50회 {row['grade']} {row['phase_raw']}",
            exam_kind="정기검정", round_label="제50회",
            phase=row["phase"], phase_raw=row["phase_raw"],
            schedule_year="2027", schedule_year_basis="official_issuer_notice",
            registration_start=row["registration_start"],
            registration_end=row["registration_end"],
            online_registration_raw="12월 1일 16:00~12월 10일 16:00 (공고 문맥상 2026년)",
            online_registration_start=row["registration_start"],
            online_registration_end=row["registration_end"],
            exam_date_raw="2027년 1월 10일",
            exam_start=row["exam_start"], exam_end=row["exam_start"],
            exam_start_time=row["exam_start_time"], result_date=None,
        )
        result.append(event)
    return result


def import_events(connection: sqlite3.Connection, events: list[dict]) -> None:
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID, "title": "2027.1.10 관리소ERP운영사 50회 정기검정 접수안내",
            "provider": ISSUER, "source_url": SOURCE_URL,
            "raw_path": NOTICE.relative_to(ROOT).as_posix(),
            "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
            "source_modified_at": None, "sha256": EXPECTED_SHA256, "rows": len(events),
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, events)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    rows = official_rows()
    with sqlite3.connect(args.database, timeout=30) as connection:
        identity = catalog_identity(connection)
        events = build_events(rows, identity)
        if args.do_import:
            import_events(connection, events)
    args.audit_output.write_text(json.dumps({
        "checked_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "qualification": identity,
        "pqi_url": PQI_URL,
        "pqi_2025_one_grade_acquirers": {"grade": "1급", "count": 1124},
        "source_url": SOURCE_URL,
        "raw_path": NOTICE.relative_to(ROOT).as_posix(),
        "source_sha256": EXPECTED_SHA256,
        "registration_year_basis": "Notice for 2027-01-10 exam was posted and registration opened in December 2026; source says month/day but omits year in application line.",
        "conditional_extra_registration": "12월 11일 10:00~12월 14일 16:00, only if cancellations create vacancies; not stored as guaranteed period",
        "official_result_raw": OFFICIAL_RESULT_RAW,
        "result_date_reason": "Official text prints 2026-01-22, before 2027-01-10 exam; do not infer a corrected year/day.",
        "events": rows,
        "shared_database_modified": args.do_import,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events),
                      "exam_start": EXPECTED_EXAM}))


if __name__ == "__main__":
    main()
