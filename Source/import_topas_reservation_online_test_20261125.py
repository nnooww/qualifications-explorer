"""Import TOPAS's published institution-specific 항공예약 online-test sessions.

Uses pinned official HTML, validates the qualification registration against the
issuer's certificate page and the local PQI catalog, and skips a source row
whose displayed end date precedes its start date.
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
LIST_RAW = ROOT / "raw" / "topas_online_test_20261125.html"
IDENTITY_RAW = ROOT / "raw" / "topas_certificate_20261125.html"
AUDIT = ROOT / "audit_topas_reservation_online_test_20261125.json"
LIST_URL = "https://www.topasweb.com/user/subj/SubjSeqUserList.do?searchEduCategoryCd=DAAA03"
IDENTITY_URL = "https://www.topasweb.com/user/intro/TopasCertificate.do?_menuNo=237"
SOURCE_ID = "topas-reservation-online-test-20261125"
QUALIFICATION_ID = "P:2017-001266"
LIST_SHA = "63f169c1c0f20758e7067cb47a54e66e1a3fc74594fbb62e74ae4ef5f17b3488"
IDENTITY_SHA = "f613b675ec08e5b47f0581ddfede718c775f40bb595f86c208bca7c9e3b05c1a"
AS_OF = date(2026, 11, 25)
AS_OF_TIME = (21, 18)  # KST when this qualification's source was first imported.
REMOVED_FROM_CURRENT_LIST = {
    # The 2026-11-27 official list no longer shows this 11/29 16:30 session.
    # The issuer has not published a reason. Do not restore it from the older snapshot.
    "B026126112302": "absent from the 2026-11-27 official list; reason not published",
}
COURSE_ID = re.compile(r"fnCmdView\(this, '([A-Z0-9]+)'\)")
SHORT_DATE = re.compile(r"(?P<year>\d\d)/(?P<month>\d\d)/(?P<day>\d\d)")
DATE_RANGE = re.compile(r"^\s*(\d\d/\d\d/\d\d)\s*~\s*(\d\d/\d\d/\d\d)\s*$")
TITLE_SUFFIX = re.compile(r"_(\d\d)/(\d\d)_(\d\d):(\d\d)$")


def pinned(path: Path, expected_sha: str) -> bytes:
    data = path.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    if sha != expected_sha:
        raise ValueError(f"Pinned source changed: {path.name}: {sha}")
    return data


def short_date(value: str) -> date:
    match = SHORT_DATE.fullmatch(value)
    if not match:
        raise ValueError(f"Unexpected TOPAS date: {value!r}")
    return date(2000 + int(match["year"]), int(match["month"]), int(match["day"]))


def identity(connection: sqlite3.Connection) -> dict:
    row = connection.execute(
        "SELECT id,name,grade,managing_body,status,registration_number,family "
        "FROM qualification WHERE id=?", (QUALIFICATION_ID,),
    ).fetchone()
    got = dict(row) if row else None
    expected = {
        "id": QUALIFICATION_ID,
        "name": "항공예약",
        "grade": "1급,2급",
        "managing_body": "토파스여행정보주식회사",
        "status": "등록완료",
        "registration_number": "2017-001266",
        "family": "private",
    }
    if got != expected:
        raise ValueError(f"PQI catalog identity changed: {got!r}")
    certificate = BeautifulSoup(pinned(IDENTITY_RAW, IDENTITY_SHA), "html.parser").get_text(" ", strip=True)
    for marker in ("항공예약", "2017-001266", "토파스여행정보"):
        if marker not in certificate:
            raise ValueError(f"Issuer certificate page missing {marker!r}")
    return got


def listed_sessions() -> tuple[list[dict], list[dict]]:
    soup = BeautifulSoup(pinned(LIST_RAW, LIST_SHA), "html.parser")
    page_text = soup.get_text(" ", strip=True)
    if "Online Test 신청" not in page_text:
        raise ValueError("Official page no longer identifies its Online Test list")
    sessions = []
    excluded = []
    seen = set()
    for row_number, tr in enumerate(soup.find_all("tr"), start=1):
        cells = tr.find_all("td", recursive=False)
        if len(cells) != 5 or cells[2].get_text(" ", strip=True) != "항공예약 2급":
            continue
        button = cells[1].find("button")
        if not button:
            continue
        course = COURSE_ID.fullmatch(button.get("onclick", ""))
        period = DATE_RANGE.fullmatch(cells[3].get_text(" ", strip=True))
        title = button.get_text(" ", strip=True)
        suffix = TITLE_SUFFIX.search(title)
        if not course or not period or not suffix:
            raise ValueError(f"Unrecognised TOPAS course row {row_number}: {title}")
        exam_start = short_date(period[1])
        exam_end = short_date(period[2])
        if exam_start < AS_OF:
            continue
        if (exam_start.month, exam_start.day) != (int(suffix[1]), int(suffix[2])):
            raise ValueError(f"Title and date column disagree on row {row_number}")
        course_id = course[1]
        if course_id in REMOVED_FROM_CURRENT_LIST:
            excluded.append({
                "course_id": course_id,
                "title": title,
                "displayed_period": cells[3].get_text(" ", strip=True),
                "reason": REMOVED_FROM_CURRENT_LIST[course_id],
            })
            continue
        if exam_start == AS_OF and (int(suffix[3]), int(suffix[4])) <= AS_OF_TIME:
            excluded.append({
                "course_id": course_id,
                "title": title,
                "displayed_period": cells[3].get_text(" ", strip=True),
                "reason": "the listed 15:30 session had already started before the 2026-11-25 21:18 KST import",
            })
            continue
        detail = soup.find("tr", id=f"trDesc{course_id}")
        if not detail:
            raise ValueError(f"No application detail for {course_id}")
        detail_text = detail.get_text(" ", strip=True)
        application = re.search(r"신청 기간\s*(\d\d/\d\d/\d\d)\s*~\s*(\d\d/\d\d/\d\d)", detail_text)
        if not application:
            raise ValueError(f"No application period for {course_id}")
        application_start = short_date(application[1])
        application_end = short_date(application[2])
        if application_start > application_end or application_end > exam_start:
            raise ValueError(f"Invalid application period for {course_id}")
        if exam_end < exam_start:
            excluded.append({
                "course_id": course_id, "title": title,
                "displayed_period": cells[3].get_text(" ", strip=True),
                "reason": "official date-range column ends before it starts; the title alone is insufficient to resolve the error",
            })
            continue
        if exam_start != exam_end:
            raise ValueError(f"Unexpected multi-day TOPAS online test: {course_id}")
        course_prefix = title.split("]", 1)[-1].rsplit("_", 2)[0]
        center = course_prefix.split("_", 1)[-1].strip()
        if not center:
            raise ValueError(f"Missing institution in {title!r}")
        key = (exam_start.isoformat(), suffix[3] + ":" + suffix[4], center)
        if key in seen:
            raise ValueError(f"Duplicate TOPAS session {key!r}")
        seen.add(key)
        sessions.append({
            "course_id": course_id,
            "row_number": row_number,
            "raw_title": title,
            "center": center,
            "exam_start": exam_start.isoformat(),
            "exam_start_time": suffix[3] + ":" + suffix[4],
            "registration_start": application_start.isoformat(),
            "registration_end": application_end.isoformat(),
            "raw_period": cells[3].get_text(" ", strip=True),
            "raw_detail": detail_text,
        })
    if len(sessions) != 21 or len(excluded) != 2:
        raise ValueError(f"Expected 21 current-list sessions and 2 excluded source rows, got {len(sessions)} and {len(excluded)}")
    return sessions, excluded


def event_for(row: dict) -> dict:
    event = empty_event(f"{SOURCE_ID}:{row['course_id']}", SOURCE_ID, row["row_number"], "항공예약", row)
    event.update(
        source_record_id=row["course_id"],
        source_record_url=LIST_URL,
        qualification_id=QUALIFICATION_ID,
        qualification_type="등록민간자격",
        exam_title=f"항공예약 2급 온라인 시험, {row['center']} 개설 회차 (응시 가능 여부 확인)",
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
        exam_end=row["exam_start"],
        exam_start_time=row["exam_start_time"],
        exam_location=f"온라인, {row['center']} 개설 회차",
    )
    return event


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    with sqlite3.connect(args.database, timeout=30) as connection:
        connection.row_factory = sqlite3.Row
        registration = identity(connection)
        rows, excluded = listed_sessions()
        events = [event_for(row) for row in rows]
        if args.do_import:
            source = {
                "id": SOURCE_ID,
                "title": "토파스 항공예약 2급 기관별 Online Test 신청 목록",
                "provider": "토파스여행정보주식회사",
                "source_url": LIST_URL,
                "raw_path": str(LIST_RAW.relative_to(ROOT)).replace("\\", "/"),
                "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
                "source_modified_at": None,
                "sha256": LIST_SHA,
                "rows": len(rows),
            }
            connection.execute("PRAGMA foreign_keys=ON")
            with connection:
                upsert_source(connection, source)
                connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
                connection.executemany(INSERT_EVENT, events)
    AUDIT.write_text(json.dumps({
        "checked_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "qualification": registration,
        "list_url": LIST_URL,
        "identity_url": IDENTITY_URL,
        "list_raw_path": str(LIST_RAW.relative_to(ROOT)).replace("\\", "/"),
        "identity_raw_path": str(IDENTITY_RAW.relative_to(ROOT)).replace("\\", "/"),
        "list_sha256": LIST_SHA,
        "identity_sha256": IDENTITY_SHA,
        "imported": args.do_import,
        "valid_future_events": len(rows),
        "excluded_source_rows": excluded,
        "scope_note": "Institution-specific Online Test sessions. Public list does not establish who may enroll in each session; titles preserve the opening institution and direct applicants to verify eligibility. Date on the list is a one-day Online Test period, not a nationwide common session.",
        "events": rows,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "future_events": len(rows), "excluded": len(excluded), "first": min(x["exam_start"] for x in rows), "last": max(x["exam_start"] for x in rows)}))


if __name__ == "__main__":
    main()
