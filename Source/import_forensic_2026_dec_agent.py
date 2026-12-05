"""Import the four official 2026 digital-forensics exam stages.

Default mode validates frozen primary sources and the existing catalog
read-only. Use --import to insert these 2026 stages.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sqlite3

from audit_forensic_2026_dec_agent import (
    API_URL, AUDIT, EXPECTED, ISSUER, QID, ROOT, SCHEDULE_URL, pqi_proof,
    schedule_rows,
)
from build_exam_events import INSERT_EVENT, empty_event, upsert_source


SOURCE_ID = "forensic-2026-official-api-20261206"


def frozen(source: dict) -> bytes:
    body = (ROOT / source["raw_path"]).read_bytes()
    if len(body) != source["bytes"] or hashlib.sha256(body).hexdigest() != source["sha256"]:
        raise ValueError(f"Frozen official source changed: {source['raw_path']}")
    return body


def checked_audit() -> tuple[dict, list[dict]]:
    audit = json.loads(AUDIT.read_text("utf-8"))
    if audit["qualification_id"] != QID or audit["issuer"] != ISSUER:
        raise ValueError("Wrong qualification identity in audit")
    if audit["issuer_schedule_page"]["url"] != SCHEDULE_URL:
        raise ValueError("Wrong issuer schedule URL")
    if not audit["issuer_schedule_api"]["url"].startswith(API_URL + "?"):
        raise ValueError("Wrong issuer API URL")
    if audit["pqi_source"]["url"] != "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=2672":
        raise ValueError("Wrong PQI detail URL")
    if audit["date_mapping"]["result_date"] != "examAnnounceDate (공식 표의 발표)" or (
        audit["date_mapping"]["result_date_end"] != "examFinalDate (공식 표의 최종)"
    ):
        raise ValueError("Forensics result milestones were conflated")
    if "2026연간일정" not in frozen(audit["issuer_schedule_page"]).decode("utf-8", errors="replace"):
        raise ValueError("Frozen issuer schedule page changed")
    rows = schedule_rows(frozen(audit["issuer_schedule_api"]))
    if len(rows) != len(EXPECTED):
        raise ValueError("Wrong official stage count")
    if pqi_proof(frozen(audit["pqi_source"])) != audit["pqi_acquisition_evidence"]:
        raise ValueError("Frozen PQI proof differs from audit")
    expected_stages = [
        {key: row[key] for key in (
            "examId", "examNm", "examSession", "examType", "examStartDate",
            "examEndDate", "examDate", "examAnnounceDate", "examFinalDate",
            "examStartTime", "examEndTime",
        )}
        for row in rows
    ]
    if expected_stages != audit["official_stages"]:
        raise ValueError("Frozen issuer JSON differs from audit")
    return audit, rows


def make_events(rows: list[dict]) -> list[dict]:
    events = []
    for index, row in enumerate(rows, 1):
        phase = "written" if row["examType"] == "필기" else "practical"
        number = int(row["examSession"])
        event = empty_event(
            f"{SOURCE_ID}:{row['examId']}", SOURCE_ID, index,
            "디지털포렌식전문가",
            {"official_api_row": row, "registration_number": QID[2:]},
        )
        event.update(
            source_record_id=str(row["examId"]),
            source_record_url=SCHEDULE_URL,
            qualification_id=QID,
            qualification_type="공인민간자격",
            exam_title=f"2026년 제{number}회 디지털포렌식 전문가 2급 {row['examType']}",
            exam_kind="정기시험",
            round_label=f"제{number}회 2급",
            phase=phase,
            phase_raw=row["examType"],
            schedule_year="2026",
            schedule_year_basis="official_issuer_api",
            registration_start=row["examStartDate"],
            registration_end=row["examEndDate"],
            exam_date_raw=row["examDate"],
            exam_start=row["examDate"],
            exam_end=row["examDate"],
            exam_start_time=row["examStartTime"],
            result_date=row["examAnnounceDate"],
            result_date_end=row["examFinalDate"],
        )
        events.append(event)
    if len(events) != 4 or len({e["id"] for e in events}) != 4:
        raise ValueError("Expected four unique 2026 exam stages")
    return events


def verify_catalog(connection: sqlite3.Connection, events: list[dict]) -> None:
    row = connection.execute(
        "SELECT name,managing_body,status,registration_number,accredited,grade_accredited "
        "FROM qualification WHERE id=?", (QID,),
    ).fetchone()
    if row != ("디지털포렌식전문가", ISSUER, "등록완료", QID[2:],
               "부분공인", "1급(N),2급(Y)"):
        raise ValueError(f"Catalog identity changed: {row}")
    for event in events:
        other = connection.execute(
            "SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=? "
            "AND phase=? AND source_id<>? LIMIT 1",
            (QID, event["exam_start"], event["phase"], SOURCE_ID),
        ).fetchone()
        if other:
            raise ValueError(f"Exam stage already saved by another source: {other[0]}")


def import_events(connection: sqlite3.Connection, audit: dict, events: list[dict]) -> None:
    verify_catalog(connection, events)
    connection.execute("PRAGMA foreign_keys=ON")
    source = audit["issuer_schedule_api"]
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "한국포렌식학회 2026년 디지털포렌식 전문가 2급 연간 일정",
            "provider": ISSUER,
            "source_url": SCHEDULE_URL,
            "raw_path": source["raw_path"],
            "retrieved_at_kst": audit["checked_at_kst"],
            "source_modified_at": None,
            "sha256": source["sha256"],
            "rows": len(events),
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, events)
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("Forensics import violates a catalog foreign key")
    count = connection.execute(
        "SELECT count(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,),
    ).fetchone()[0]
    if count != 4:
        raise ValueError(f"Expected four saved stages, got {count}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    audit, rows = checked_audit()
    events = make_events(rows)
    if args.do_import:
        with sqlite3.connect(args.database, timeout=30) as connection:
            import_events(connection, audit, events)
    else:
        with sqlite3.connect(f"file:{args.database.resolve()}?mode=ro", uri=True) as connection:
            verify_catalog(connection, events)
    print(json.dumps({
        "imported": args.do_import,
        "qualification_id": QID,
        "stages": len(events),
        "last_exam": events[-1]["exam_start"],
        "pending_result": events[-1]["result_date"],
        "cumulative_unique_over_1000_proven": False,
    }, ensure_ascii=True))


if __name__ == "__main__":
    main()
