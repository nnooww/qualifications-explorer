"""Apply the 2026-11-27 TOPAS reservation-test list change.

The old 11/29 16:30 course ID is no longer in the official list, so it is
removed from active exam events without asserting cancellation. The newly
listed 15:30 course is recorded under a separate pinned source.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, upsert_source
from import_topas_reservation_online_test_20261125 import (
    DATE_RANGE,
    LIST_URL,
    QUALIFICATION_ID,
    SOURCE_ID as OLD_SOURCE_ID,
    TITLE_SUFFIX,
    event_for,
    identity,
    short_date,
)


ROOT = Path(__file__).resolve().parent
SNAPSHOT = ROOT / "raw" / "recheck_20261127_topas_reservation.html"
SHA256 = "a937ce394c949eec00cf77d52244ad576c1f1f0aba0153fdcde58a590bb88d24"
SOURCE_ID = "topas-reservation-current-20261127"
OLD_COURSE_ID = "B026126112302"
NEW_COURSE_ID = "B026126112701"
AUDIT = ROOT / "audit_topas_reservation_recheck_20261127.json"
KST = timezone(timedelta(hours=9))


def parse_current() -> dict:
    content = SNAPSHOT.read_bytes()
    if hashlib.sha256(content).hexdigest() != SHA256:
        raise ValueError("Pinned 2026-11-27 TOPAS page changed")
    soup = BeautifulSoup(content, "html.parser")
    if "Online Test 신청" not in soup.get_text(" ", strip=True):
        raise ValueError("TOPAS page is not the Online Test application list")
    if soup.find("tr", id=f"trDesc{OLD_COURSE_ID}"):
        raise ValueError("Old 16:30 TOPAS course still appears in the current snapshot")
    matches = [button for button in soup.select("button[onclick]")
               if button.get("onclick") == f"fnCmdView(this, '{NEW_COURSE_ID}')"]
    if len(matches) != 1:
        raise ValueError("Expected exactly one new 15:30 TOPAS course")
    button = matches[0]
    row = button.find_parent("tr")
    cells = row.find_all("td", recursive=False)
    if len(cells) != 5 or cells[2].get_text(" ", strip=True) != "항공예약 2급":
        raise ValueError("New TOPAS course has wrong qualification or table shape")
    title = button.get_text(" ", strip=True)
    period = DATE_RANGE.fullmatch(cells[3].get_text(" ", strip=True))
    suffix = TITLE_SUFFIX.search(title)
    if not period or not suffix:
        raise ValueError("New TOPAS course date or title format changed")
    exam_start = short_date(period[1])
    exam_end = short_date(period[2])
    center = title.split("]", 1)[-1].rsplit("_", 2)[0].split("_", 1)[-1].strip()
    if (exam_start.isoformat(), exam_end.isoformat(), center,
            suffix[3] + ":" + suffix[4]) != (
                "2026-11-29", "2026-11-29", "코리아취업아카데미부산", "15:30"):
        raise ValueError("New TOPAS course differs from the verified 11/27 listing")
    detail = soup.find("tr", id=f"trDesc{NEW_COURSE_ID}")
    if not detail:
        raise ValueError("New TOPAS course lacks its application detail")
    detail_text = detail.get_text(" ", strip=True)
    application = re.search(r"신청 기간\s*(\d\d/\d\d/\d\d)\s*~\s*(\d\d/\d\d/\d\d)", detail_text)
    if not application:
        raise ValueError("New TOPAS course lacks an application period")
    registration_start = short_date(application[1])
    registration_end = short_date(application[2])
    if (registration_start.isoformat(), registration_end.isoformat()) != (
            "2026-11-27", "2026-11-29"):
        raise ValueError("New TOPAS application period changed")
    row_number = list(soup.find_all("tr")).index(row) + 1
    return {
        "course_id": NEW_COURSE_ID,
        "row_number": row_number,
        "raw_title": title,
        "center": center,
        "exam_start": exam_start.isoformat(),
        "exam_start_time": "15:30",
        "registration_start": registration_start.isoformat(),
        "registration_end": registration_end.isoformat(),
        "raw_period": cells[3].get_text(" ", strip=True),
        "raw_detail": detail_text,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    row = parse_current()
    event = event_for(row)
    event["id"] = f"{SOURCE_ID}:{NEW_COURSE_ID}"
    event["source_id"] = SOURCE_ID
    with sqlite3.connect(args.database, timeout=30) as connection:
        connection.row_factory = sqlite3.Row
        qualification = identity(connection)
        duplicate = connection.execute(
            "SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=? "
            "AND exam_start_time=? AND exam_location=? AND id<>?",
            (QUALIFICATION_ID, event["exam_start"], event["exam_start_time"],
             event["exam_location"], event["id"]),
        ).fetchone()
        if duplicate:
            raise ValueError(f"New TOPAS course duplicates {duplicate['id']}")
        if args.do_import:
            connection.execute("PRAGMA foreign_keys=ON")
            with connection:
                upsert_source(connection, {
                    "id": SOURCE_ID,
                    "title": "TOPAS 항공예약 2급 2026년 11월 27일 현재 과정 목록",
                    "provider": "토파스여행정보주식회사",
                    "source_url": LIST_URL,
                    "raw_path": str(SNAPSHOT.relative_to(ROOT)).replace("\\", "/"),
                    "retrieved_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
                    "source_modified_at": None,
                    "sha256": SHA256,
                    "rows": 1,
                })
                connection.execute(
                    "DELETE FROM exam_event WHERE source_id=? AND source_record_id=?",
                    (OLD_SOURCE_ID, OLD_COURSE_ID),
                )
                connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
                connection.execute(INSERT_EVENT, event)
            old_count = connection.execute(
                "SELECT COUNT(*) FROM exam_event WHERE source_id=? AND source_record_id=?",
                (OLD_SOURCE_ID, OLD_COURSE_ID),
            ).fetchone()[0]
            new_count = connection.execute(
                "SELECT COUNT(*) FROM exam_event WHERE source_id=? AND source_record_id=?",
                (SOURCE_ID, NEW_COURSE_ID),
            ).fetchone()[0]
            if old_count != 0 or new_count != 1:
                raise ValueError("TOPAS active-list replacement did not persist")
    AUDIT.write_text(json.dumps({
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "imported": args.do_import,
        "qualification": qualification,
        "source_url": LIST_URL,
        "snapshot": str(SNAPSHOT.relative_to(ROOT)).replace("\\", "/"),
        "sha256": SHA256,
        "excluded_old_course_id": OLD_COURSE_ID,
        "exclusion_reason": "Official 2026-11-27 list no longer shows the old 11/29 16:30 course; the issuer has not published a reason. Cancellation is not asserted.",
        "added_course": row,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "old_active": 0,
                      "new_course_id": NEW_COURSE_ID, "exam_start": row["exam_start"]}))


if __name__ == "__main__":
    main()
