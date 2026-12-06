"""Replace upcoming TOPAS online-test sittings with the pinned 2026-12-06 list.

The issuer can add, reschedule, or remove institution-specific sessions. A
session absent from the current listing is excluded without claiming that the
issuer formally cancelled it. No result day is inferred.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from audit_topas_live_recheck_20261206 import RAW, URL, parse_page
from build_exam_events import INSERT_EVENT, empty_event, upsert_source
from import_topas_online_test_20261125 import identity as ticketing_identity
from import_topas_reservation_online_test_20261125 import identity as reservation_identity


ROOT = Path(__file__).resolve().parent
AUDIT = ROOT / "audit_topas_live_import_20261206.json"
SOURCE_ID = "topas-online-test-live-20261206"
SHA256 = "47eff8ac3790fb3c2d6c48b471eb7e6b273c877fb49e775d3c06d40e26c0c527"
CUTOVER = "2026-12-06"
KST = timezone(timedelta(hours=9))
TITLE = re.compile(
    r"^\[민간자격증 항공(예약|발권) 2급\]"
    r"(항공예약|항공운임|항공발권)_(.+)_(\d\d)/(\d\d)_(\d\d):(\d\d)(?:_.+)?$"
)
IDENTITIES = {
    "항공예약 2급": ("P:2017-001266", "항공예약"),
    "항공발권 2급": ("P:2017-001265", "항공발권"),
}


def current_rows() -> list[dict]:
    raw = RAW.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SHA256:
        raise ValueError("The pinned 2026-12-06 TOPAS list changed")
    rows, malformed = parse_page(raw)
    if malformed:
        raise ValueError(f"TOPAS has unparsed qualification rows: {malformed!r}")
    future = [dict(row, course_id=key) for key, row in rows.items() if row["exam_start"] >= CUTOVER]
    if len(future) != 35 or len({row["course_id"] for row in future}) != 35:
        raise ValueError(f"Expected 35 distinct current TOPAS sessions, got {len(future)}")
    for row in future:
        match = TITLE.fullmatch(row["title"])
        if not match:
            raise ValueError(f"Unrecognized TOPAS title: {row['title']!r}")
        title_qualification = "항공예약 2급" if match[1] == "예약" else "항공발권 2급"
        if title_qualification != row["qualification"]:
            raise ValueError(f"TOPAS title and qualification column disagree: {row['course_id']}")
        if match[2] not in ({"항공예약"} if match[1] == "예약" else {"항공운임", "항공발권"}):
            raise ValueError(f"TOPAS title prefix changed: {row['course_id']}")
        if (row["exam_start"][5:7], row["exam_start"][8:10]) != (match[4], match[5]):
            raise ValueError(f"TOPAS title and date disagree: {row['course_id']}")
        if row["exam_start"] != row["exam_end"]:
            raise ValueError(f"Unexpected multi-day TOPAS Online Test: {row['course_id']}")
        if not row["registration_start"] or not row["registration_end"]:
            raise ValueError(f"TOPAS application period missing: {row['course_id']}")
        if not (row["registration_start"] <= row["registration_end"] <= row["exam_start"]):
            raise ValueError(f"Invalid TOPAS application period: {row['course_id']}")
        row["center"] = match[3].strip()
        row["exam_start_time"] = f"{match[6]}:{match[7]}"
        if not row["center"] or not (0 <= int(match[6]) <= 23 and 0 <= int(match[7]) <= 59):
            raise ValueError(f"Invalid TOPAS center or time: {row['course_id']}")
    return future


def event_for(row: dict) -> dict:
    qualification_id, name = IDENTITIES[row["qualification"]]
    event = empty_event(f"{SOURCE_ID}:{row['course_id']}", SOURCE_ID, row["source_row"], name, row)
    event.update(
        source_record_id=row["course_id"],
        source_record_url=URL,
        qualification_id=qualification_id,
        qualification_type="등록민간자격",
        exam_title=f"{row['qualification']} 온라인 시험, {row['center']} 개설 회차 (응시 가능 여부 확인)",
        exam_kind="기관별 온라인 테스트",
        phase="unspecified",
        phase_raw="Online Test",
        schedule_year=row["exam_start"][:4],
        schedule_year_basis="official_topas_online_test_list",
        registration_start=row["registration_start"],
        registration_end=row["registration_end"],
        online_registration_raw=f"{row['registration_start']}~{row['registration_end']}",
        online_registration_start=row["registration_start"],
        online_registration_end=row["registration_end"],
        exam_date_raw=row["exam_start"],
        exam_start=row["exam_start"],
        exam_end=row["exam_end"],
        exam_start_time=row["exam_start_time"],
        exam_location=f"온라인, {row['center']} 개설 회차",
    )
    return event


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    rows = current_rows()
    events = [event_for(row) for row in rows]
    with sqlite3.connect(args.database, timeout=30) as connection:
        connection.row_factory = sqlite3.Row
        identities = [reservation_identity(connection), ticketing_identity(connection)]
        old_rows = [dict(row) for row in connection.execute(
            "SELECT id,source_record_id,exam_start,registration_start,registration_end "
            "FROM exam_event WHERE qualification_id IN ('P:2017-001265','P:2017-001266') "
            "AND exam_start>=? AND source_id LIKE 'topas-%' ORDER BY id", (CUTOVER,),
        )]
        if args.do_import:
            connection.execute("PRAGMA foreign_keys=ON")
            with connection:
                upsert_source(connection, {
                    "id": SOURCE_ID,
                    "title": "토파스 항공예약 및 발권 2급 2026년 12월 6일 현재 Online Test 목록",
                    "provider": "토파스여행정보주식회사",
                    "source_url": URL,
                    "raw_path": str(RAW.relative_to(ROOT)).replace("\\", "/"),
                    "retrieved_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
                    "source_modified_at": None,
                    "sha256": SHA256,
                    "rows": len(rows),
                })
                connection.execute(
                    "DELETE FROM exam_event WHERE qualification_id IN ('P:2017-001265','P:2017-001266') "
                    "AND exam_start>=? AND source_id LIKE 'topas-%'", (CUTOVER,),
                )
                connection.executemany(INSERT_EVENT, events)
            saved = connection.execute(
                "SELECT COUNT(*),COUNT(DISTINCT source_record_id) FROM exam_event WHERE source_id=?",
                (SOURCE_ID,),
            ).fetchone()
            if tuple(saved) != (35, 35):
                raise ValueError("TOPAS current list was not stored exactly once")
    report = {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "imported": args.do_import,
        "official_url": URL,
        "raw_path": str(RAW.relative_to(ROOT)).replace("\\", "/"),
        "sha256": SHA256,
        "qualification_identities": identities,
        "old_upcoming_count": len(old_rows),
        "current_upcoming_count": len(rows),
        "current_course_ids": [row["course_id"] for row in rows],
        "reason": "Official live list changed; replaced future institution-specific sessions with the current list. Missing old IDs are not labelled cancelled.",
    }
    AUDIT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "old": len(old_rows), "current": len(rows)}))


if __name__ == "__main__":
    main()
