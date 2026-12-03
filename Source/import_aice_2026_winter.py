"""Import announced AICE Future, Junior, Basic, Associate winter 2026 exams.

The official schedule is rendered by the issuer's JavaScript bundle. The
reviewed bundle is hash-pinned. The issuer separately cancelled its December
Professional session, so no Professional event is imported here.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
JS = ROOT / "raw" / "aice_schedule_chunk_20261125.js"
AUDIT = ROOT / "audit_aice_2026_winter.json"
SOURCE_ID = "aice-2026-winter"
SOURCE_URL = "https://aice.study/certi/examSchedule"
CANCELLATION_URL = "https://aice.study/board/notice/detail/14641"
EXPECTED_SHA256 = "604ecfa59da4d1adbaedcd7fe0b8f5cc1a6041ceaffa930c76b76e5f10011834"
IDENTITIES = (
    ("P:2023-003043", "AICE Future", "2023-003043"),
    ("P:2022-004642", "AI CERTIFICATE FOR EVERYONE", "2022-004642"),
)
SCHEDULES = (
    ("future", "P:2023-003043", "2026-10-26", "2026-11-21",
     ("2026-11-28",), "2026-12-12"),
    ("junior", "P:2022-004642", "2026-10-26", "2026-11-21",
     ("2026-11-28",), "2026-12-12"),
    ("basic", "P:2022-004642", "2026-11-23", "2026-12-11",
     ("2026-12-18", "2026-12-19"), "2027-01-02"),
    ("associate", "P:2022-004642", "2026-11-23", "2026-12-11",
     ("2026-12-18", "2026-12-19"), "2027-01-02"),
)


def official_rows() -> list[dict]:
    raw = JS.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED_SHA256:
        raise ValueError("Official AICE schedule bundle changed; review before importing")
    source = raw.decode("utf-8")
    if "2026년도 일정" not in source:
        raise ValueError("Official AICE schedule year changed")
    rows = []
    for grade, qid, registration_start, registration_end, exam_dates, result in SCHEDULES:
        # All target sessions are the 6th round. Bound the check to its row
        # so an unrelated grade or earlier round cannot satisfy it.
        marker = f'"data-grade":"{grade}"}},[(0,d.Lk)("td",'
        starts = [m.start() for m in re.finditer(re.escape(marker), source)]
        snippets = [source[start:start + 1300] for start in starts
                    if '"6회"' in source[start:start + 110]]
        if len(snippets) != 1:
            raise ValueError(f"Expected one AICE {grade} 6th-round row")
        snippet = snippets[0]
        for day in exam_dates:
            expected = f'"{int(day[5:7]):02d}.{int(day[8:10]):02d}('
            if expected not in snippet:
                raise ValueError(f"AICE {grade} exam day missing: {day}")
        start_text = f'"{registration_start[5:7]}.{registration_start[8:10]}('
        end_text = f'{registration_end[5:7]}.{registration_end[8:10]}('
        result_text = f'"{result[5:7]}.{result[8:10]}('
        if (start_text not in snippet or end_text not in snippet
                or result_text not in snippet):
            raise ValueError(f"AICE {grade} registration or result changed")
        if grade == "future" and not all(x in snippet for x in ('"3급"', '"2급"', '"1급"')):
            raise ValueError("AICE Future grade scope changed")
        for day in exam_dates:
            rows.append({
                "grade": grade, "qualification_id": qid, "round": 6,
                "registration_start": registration_start,
                "registration_end": registration_end,
                "exam_date": day, "result_date": result,
                "source_bundle_sha256": EXPECTED_SHA256,
            })
    return rows


def catalog_identities(connection: sqlite3.Connection) -> dict[str, dict]:
    connection.row_factory = sqlite3.Row
    identities = {}
    for qid, name, registration_number in IDENTITIES:
        found = connection.execute(
            "SELECT id,name,grade,managing_body,status,registration_number,family "
            "FROM qualification WHERE id=?", (qid,),
        ).fetchone()
        if found is None:
            raise ValueError(f"AICE PQI registration missing: {qid}")
        identity = dict(found)
        if (identity["name"] != name
                or identity["registration_number"] != registration_number
                or identity["managing_body"] != "주식회사 케이티"
                or identity["status"] != "등록완료"
                or identity["family"] != "private"):
            raise ValueError(f"AICE PQI identity changed: {identity}")
        if qid == "P:2022-004642" and not all(
                item in identity["grade"] for item in ("Associate", "Basic", "Junior")):
            raise ValueError("AICE grade scope changed")
        identities[qid] = identity
    return identities


def build_event(row: dict, identity: dict, source_row: int) -> dict:
    grade = row["grade"]
    day = row["exam_date"]
    event = empty_event(f"{SOURCE_ID}:{grade}:{day}", SOURCE_ID, source_row,
                        identity["name"], row)
    event.update(
        source_record_id=f"2026:6:{grade}:{day}", source_record_url=SOURCE_URL,
        qualification_id=identity["id"], qualification_type="등록민간자격",
        exam_title=f"2026년 AICE {grade.title()} 6회",
        exam_kind="정기시험", round_label="6회",
        phase="unspecified", phase_raw="시험",
        schedule_year="2026", schedule_year_basis="official_issuer_announcement",
        registration_start=row["registration_start"],
        registration_end=row["registration_end"],
        online_registration_raw=f"{row['registration_start']}~{row['registration_end']}",
        online_registration_start=row["registration_start"],
        online_registration_end=row["registration_end"],
        exam_date_raw=row["exam_date"], exam_start=day, exam_end=day,
        result_date=row["result_date"],
    )
    return event


def import_events(connection: sqlite3.Connection, events: list[dict]) -> None:
    source = {
        "id": SOURCE_ID, "title": "2026년도 AICE 시험 일정",
        "provider": "KT AICE", "source_url": SOURCE_URL,
        "raw_path": str(JS.relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "source_modified_at": None, "sha256": EXPECTED_SHA256, "rows": len(events),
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
        identities = catalog_identities(connection)
        events = [build_event(row, identities[row["qualification_id"]], i)
                  for i, row in enumerate(rows, 1)]
        if args.do_import:
            import_events(connection, events)
    args.audit_output.write_text(json.dumps({
        "source_url": SOURCE_URL, "source_sha256": EXPECTED_SHA256,
        "professional_cancellation_source_url": CANCELLATION_URL,
        "professional_not_imported": True, "events": rows,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events)}))


if __name__ == "__main__":
    main()
