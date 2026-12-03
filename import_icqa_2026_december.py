"""Import four ICQA December 2026 exams from its official registration notice."""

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
HTML = ROOT / "raw" / "icqa_2026_dec6_notice.html"
AUDIT = ROOT / "audit_icqa_2026_december.json"
SOURCE_ID = "icqa-2026-december"
SOURCE_URL = "https://www.icqa.or.kr/cn/board/notice/646"
EXPECTED_SHA256 = "dd4e18c852a5239e341c57381621c771cad59e81dde12e1d8c4bc681ba252246"
EXAMS = (
    ("P:2008-0212", "네트워크관리사", "2008-0212", "2급 실기", "practical", "09:20"),
    ("P:2008-0213", "PC정비사", "2008-0213", "2급 실기", "practical", "11:20"),
    ("P:2021-000289", "지능형홈관리사", "2021-000289", "필기 및 실기 통합", "unspecified", "11:20"),
    ("P:2021-002652", "영상정보관리사", "2021-002652", "필기 및 실기 통합", "unspecified", "11:20"),
)


def official_rows() -> list[dict]:
    raw = HTML.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED_SHA256:
        raise ValueError("Official ICQA page changed; review before importing")
    text = BeautifulSoup(raw, "html.parser").get_text(" ", strip=True)
    start = text.find("2026년 정기검정 원서접수 안내")
    if start < 0:
        raise ValueError("ICQA registration notice not found")
    text = text[start:]
    if not re.search(r"시험일자\s*:\s*26년\s*12월\s*6일\s*일요일", text):
        raise ValueError("December examination date changed")
    registration = re.search(
        r"접수 및 결제기간\s*:\s*26년\s*11월\s*3일\s*\(화\).*?"
        r"26년\s*11월\s*6일\s*\(금\)", text)
    result = re.search(r"합격자발표\s*:\s*26년\s*12월\s*15일\s*화요일", text)
    if not registration or not result:
        raise ValueError("Registration or result date changed")
    if date(2026, 12, 6).weekday() != 6 or date(2026, 12, 15).weekday() != 1:
        raise ValueError("ICQA official weekdays conflict")
    rows = []
    for qid, name, registration_number, grade_or_mode, phase, time in EXAMS:
        if grade_or_mode == "필기 및 실기 통합":
            pattern = rf"{re.escape(name)}\(통합-실기\s*40분\+필기\s*40분"
        else:
            pattern = rf"{re.escape(name)}\s*2급\s*실기\(80분\)"
        if not re.search(rf"{re.escape(time)}\s*-\s*국가공인\s*{pattern}", text):
            raise ValueError(f"ICQA qualification or time changed: {name}")
        rows.append({
            "qualification_id": qid, "qualification_name": name,
            "registration_number": registration_number,
            "grade_or_mode": grade_or_mode, "phase": phase,
            "registration_start": "2026-11-03", "registration_end": "2026-11-06",
            "exam_date": "2026-12-06", "exam_start_time": time,
            "result_date": "2026-12-15",
            "region_caveat": "검정지역별 20명 미만이면 지역 변경 또는 취소 가능",
        })
    return rows


def catalog_identity(connection: sqlite3.Connection, row: dict) -> dict:
    connection.row_factory = sqlite3.Row
    found = connection.execute(
        "SELECT id,name,managing_body,status,registration_number,family "
        "FROM qualification WHERE id=?", (row["qualification_id"],),
    ).fetchone()
    if found is None:
        raise ValueError(f"PQI registration missing: {row['qualification_id']}")
    identity = dict(found)
    if (identity["name"] != row["qualification_name"]
            or identity["registration_number"] != row["registration_number"]
            or identity["status"] != "등록완료" or identity["family"] != "private"
            or "한국정보통신자격협회" not in identity["managing_body"]):
        raise ValueError(f"PQI identity changed: {identity}")
    return identity


def build_event(row: dict) -> dict:
    event = empty_event(f"{SOURCE_ID}:{row['registration_number']}", SOURCE_ID,
                        next(i for i, exam in enumerate(EXAMS, 1)
                             if exam[0] == row["qualification_id"]),
                        row["qualification_name"], row)
    event.update(
        source_record_id=f"2026:4:{row['registration_number']}",
        source_record_url=SOURCE_URL,
        qualification_id=row["qualification_id"],
        qualification_type="등록민간자격",
        exam_title=f"제4회 {row['qualification_name']} {row['grade_or_mode']}",
        exam_kind="정기시험", round_label="제4회",
        phase=row["phase"], phase_raw=row["grade_or_mode"],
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


def import_events(connection: sqlite3.Connection, events: list[dict]) -> None:
    source = {
        "id": SOURCE_ID, "title": "2026년 12월 6일 ICQA 정기검정 접수 안내",
        "provider": "한국정보통신자격협회", "source_url": SOURCE_URL,
        "raw_path": str(HTML.relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "source_modified_at": "2026-11-02", "sha256": EXPECTED_SHA256,
        "rows": len(events),
    }
    connection.execute("PRAGMA foreign_keys = ON")
    with connection:
        upsert_source(connection, source)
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
        for row in rows:
            catalog_identity(connection, row)
        events = [build_event(row) for row in rows]
        if args.do_import:
            import_events(connection, events)
    args.audit_output.write_text(json.dumps({
        "source_url": SOURCE_URL, "source_sha256": EXPECTED_SHA256,
        "regional_caveat": rows[0]["region_caveat"], "events": rows,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events)}))


if __name__ == "__main__":
    main()
