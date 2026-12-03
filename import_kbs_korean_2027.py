"""Audit/import the KBS Korean-language test's official 2027 planned schedule.

The KBS Korea Language Promotion Institute's 2026-09-09 notice explicitly calls
these dates tentative. The HTML snapshot is pinned by hash. Fresh later notices
should replace this source's rows after their dates are verified.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import date
from pathlib import Path

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
HTML = ROOT / "raw" / "kbs_korean_2027_notice.html"
AUDIT = ROOT / "audit_kbs_korean_2027.json"
SOURCE_ID = "kbs-korean-2027-plan"
SOURCE_URL = "https://www.kbskorean.org/articles/notice/detail/550"
EXPECTED_SHA256 = "7add47f8d0e095a2c99247d863b247d27030f42b764e3829b18f426af56b9c88"
QUALIFICATION_ID = "P:2008-0050"
DATE_RANGE = re.compile(r"(\d{1,2}/\d{1,2})~(\d{1,2}/\d{1,2})")
KOREAN_DATE = re.compile(r"(\d{1,2})월\s*(\d{1,2})일")


def iso(short: str) -> str:
    month, day = (int(value) for value in short.split("/"))
    return date(2027, month, day).isoformat()


def official_rows() -> list[dict]:
    raw = HTML.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED_SHA256:
        raise ValueError("KBS notice HTML changed; review its official dates before importing")
    html = raw.decode("utf-8")
    match = re.search(r'f\.CONTENT_FOR_META="((?:\\.|[^"\\])*)";', html)
    if not match:
        raise ValueError("KBS official notice schedule text not found")
    content = json.loads('"' + match[1] + '"')
    if "2027년 (국가공인 민간자격)KBS한국어능력시험 일정(예정)" not in content:
        raise ValueError("Unexpected KBS schedule notice")

    head, tail = content.split("접수 기간", 1)
    rounds = [int(value) for value in re.findall(r"(\d{2,3})회", head)]
    regular_text, tail = tail.split("추가 접수", 1)
    extra_text, tail = tail.split("시험", 1)
    exam_text, tail = tail.split("성적 발표", 1)
    result_text = tail.split("※", 1)[0]
    regular = DATE_RANGE.findall(regular_text)
    extra = DATE_RANGE.findall(extra_text)
    exams = KOREAN_DATE.findall(exam_text)
    results = KOREAN_DATE.findall(result_text)
    if (rounds != list(range(95, 101)) or not all(
        len(group) == 6 for group in (regular, extra, exams, results)
    )):
        raise ValueError("KBS notice must contain six complete rounds 95 through 100")

    rows = []
    for index, round_number in enumerate(rounds):
        registration_start, registration_end = map(iso, regular[index])
        extra_start, extra_end = map(iso, extra[index])
        exam_date = date(2027, *map(int, exams[index])).isoformat()
        result_date = date(2027, *map(int, results[index])).isoformat()
        if not (registration_start <= registration_end < extra_start <= extra_end < exam_date < result_date):
            raise ValueError(f"Impossible KBS date order for round {round_number}")
        rows.append({
            "round": round_number,
            "regular_registration_start": registration_start,
            "regular_registration_end": registration_end,
            "additional_registration_start": extra_start,
            "additional_registration_end": extra_end,
            "exam_date": exam_date,
            "result_date": result_date,
            "source_notice_is_tentative": True,
        })
    return rows


def catalog_identity(connection: sqlite3.Connection) -> dict:
    connection.row_factory = sqlite3.Row
    row = connection.execute(
        "SELECT id,name,managing_body,status,registration_number FROM qualification "
        "WHERE id=? AND family='private'", (QUALIFICATION_ID,),
    ).fetchone()
    if row is None:
        raise ValueError("KBS PQI registration is missing from the active catalog")
    identity = dict(row)
    if (identity["name"] != "KBS한국어능력시험"
            or identity["managing_body"] != "KBS한국방송공사"
            or identity["status"] != "등록완료"
            or identity["registration_number"] != "2008-0050"):
        raise ValueError(f"KBS PQI identity changed: {identity}")
    return identity


def build_events(rows: list[dict], identity: dict) -> list[dict]:
    events = []
    for source_row, row in enumerate(rows, start=1):
        event = empty_event(
            f"{SOURCE_ID}:{row['round']}", SOURCE_ID, source_row, identity["name"], row,
        )
        event.update(
            source_record_id=f"notice:550:round:{row['round']}",
            source_record_url=SOURCE_URL,
            qualification_id=identity["id"],
            qualification_type="공인민간자격",
            exam_title="2027년 KBS한국어능력시험 예정 일정",
            exam_kind="정기시험(예정)",
            round_label=f"제{row['round']}회",
            phase="unspecified",
            phase_raw="시험",
            schedule_year="2027",
            schedule_year_basis="official_tentative_announcement",
            registration_start=row["regular_registration_start"],
            registration_end=row["regular_registration_end"],
            online_registration_raw=(
                f"정규 {row['regular_registration_start']}~{row['regular_registration_end']}; "
                f"추가 {row['additional_registration_start']}~{row['additional_registration_end']}"
            ),
            online_registration_start=row["regular_registration_start"],
            online_registration_end=row["regular_registration_end"],
            exam_date_raw=row["exam_date"],
            exam_start=row["exam_date"],
            exam_end=row["exam_date"],
            result_date=row["result_date"],
        )
        events.append(event)
    return events


def import_events(connection: sqlite3.Connection, events: list[dict]) -> None:
    source = {
        "id": SOURCE_ID,
        "title": "2027년 KBS한국어능력시험 일정(예정) 안내",
        "provider": "KBS한국어진흥원",
        "source_url": SOURCE_URL,
        "raw_path": str(HTML.relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": "2026-11-24T21:50:00+09:00",
        "source_modified_at": "2026-09-09",
        "sha256": EXPECTED_SHA256,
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
        identity = catalog_identity(connection)
        events = build_events(rows, identity)
        if args.do_import:
            import_events(connection, events)
    audit = {"source_url": SOURCE_URL, "source_sha256": EXPECTED_SHA256,
             "announcement_date": "2026-09-09", "tentative": True,
             "registration_number": "2008-0050", "qualification_name": identity["name"],
             "events": [{key: event[key] for key in (
                 "round_label", "registration_start", "registration_end",
                 "exam_start", "result_date", "online_registration_raw",
             )} for event in events]}
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events), "tentative": True}))


if __name__ == "__main__":
    main()
