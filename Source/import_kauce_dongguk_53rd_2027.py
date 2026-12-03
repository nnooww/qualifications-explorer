"""Import two 53rd KAUC examination subjects named by Dongguk University."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
DONGGUK_RAW = ROOT / "raw/kauce_53rd_dongguk_two_20261127.html"
KAUCE_RAW = ROOT / "raw/kauce_53rd_2027_20261127.html"
AUDIT = ROOT / "audit_kauce_dongguk_53rd_2027.json"
DONGGUK_SHA = "40140fb0a68385516df3da26ccdab093865a77d7daec21f4784e4290229abd06"
KAUCE_SHA = "a4e89500c8fff507bcaf7fd0af2511e125b3bc9b7f2f4c0cd6e1083d98a6273f"
DONGGUK_URL = "https://edulife.dongguk.edu/ngrade/site/article/24/detail/115403"
KAUCE_URL = (
    "https://www.kauce.or.kr/home/kor/notice/bulletin_view.aspx?"
    "BulletinUID=54575dbe-a1fb-4fbe-b044-ee5ae9f6e08e&"
    "BillboardUID=0a08c73c-0cd0-4434-8e87-bbd969098183"
)
ISSUER = "사단법인한국대학평생교육원협의회"
SOURCE_ID = "kauce-53rd-dongguk-2027"
EXAM_DAY = "2027-01-05"
QUALIFICATIONS = (
    ("P:2013-2064", "명상심리지도사", "2013-2064"),
    ("P:2014-5742", "풍수인테리어지도사", "2014-5742"),
)


def verify_raw() -> None:
    dongguk = DONGGUK_RAW.read_bytes()
    kauce = KAUCE_RAW.read_bytes()
    if hashlib.sha256(dongguk).hexdigest() != DONGGUK_SHA:
        raise ValueError("Dongguk exam announcement changed")
    if hashlib.sha256(kauce).hexdigest() != KAUCE_SHA:
        raise ValueError("KAUCE 53rd announcement changed")
    university = re.sub(
        r"\s+", " ", BeautifulSoup(dongguk.decode("utf-8"), "html.parser").get_text(" ", strip=True)
    )
    association = re.sub(
        r"\s+", " ", BeautifulSoup(kauce.decode("euc-kr"), "html.parser").get_text(" ", strip=True)
    )
    for expected in (
        "제53회", "응시종목", "명상심리지도사", "풍수인테리어지도사",
        "2027년 01월 05일", "19:00", "2026.10.19", "2026.11.02",
    ):
        if expected not in university:
            raise ValueError(f"University subject, date or restriction missing: {expected}")
    if "제53회" not in association or "2027년 1월" not in association or "5(화)" not in association:
        raise ValueError("Issuing association did not announce the matching 53rd exam")


def current_qualifications(connection: sqlite3.Connection) -> list[dict]:
    connection.row_factory = sqlite3.Row
    results = []
    for identifier, name, registration in QUALIFICATIONS:
        found = connection.execute(
            "SELECT id,name,family,managing_body,status,registration_number "
            "FROM qualification WHERE id=?", (identifier,)
        ).fetchone()
        actual = dict(found) if found else None
        expected = {
            "id": identifier, "name": name, "family": "private",
            "managing_body": ISSUER, "status": "등록완료",
            "registration_number": registration,
        }
        if actual != expected:
            raise ValueError(f"Current PQI identity mismatch: {actual}")
        results.append(actual)
    return results


def make_event(item: dict, row_number: int) -> dict:
    record = item["registration_number"]
    event = empty_event(
        f"{SOURCE_ID}:{record}", SOURCE_ID, row_number, item["name"],
        {"registration_number": record, "exam": EXAM_DAY}
    )
    event.update(
        source_record_id=f"53rd:{record}",
        source_record_url=DONGGUK_URL,
        qualification_id=item["id"],
        qualification_type="등록민간자격",
        exam_title=f"제53회 {item['name']} 자격검정 (동국대 과정 수료자 또는 수료 예정자 등)",
        exam_kind="제53회 자격검정시험",
        round_label="제53회",
        phase="unspecified",
        phase_raw="공고에서 필기·실기 구분 미표기",
        schedule_year="2027",
        schedule_year_basis="official_issuer_and_member_school_notices",
        registration_start="2026-10-19",
        registration_end="2026-11-02",
        exam_date_raw="2027년 01월 05일 (화) 19:00",
        exam_start=EXAM_DAY,
        exam_end=EXAM_DAY,
        exam_start_time="19:00",
        exam_location="동국대학교 학술관",
    )
    return event


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    verify_raw()
    with sqlite3.connect(args.database, timeout=30) as connection:
        items = current_qualifications(connection)
        if args.do_import:
            connection.execute("PRAGMA foreign_keys=ON")
            with connection:
                upsert_source(connection, {
                    "id": SOURCE_ID,
                    "title": "동국대학교 2027년 제53회 한국대학평생교육원협의회 자격검정",
                    "provider": "동국대학교 미래융합교육원",
                    "source_url": DONGGUK_URL,
                    "raw_path": str(DONGGUK_RAW.relative_to(ROOT)).replace("\\", "/"),
                    "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
                    "source_modified_at": "2026-10-19",
                    "sha256": DONGGUK_SHA,
                    "rows": len(items),
                })
                connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
                connection.executemany(INSERT_EVENT, [
                    make_event(item, row_number) for row_number, item in enumerate(items, 1)
                ])
            actual = connection.execute(
                "SELECT count(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,)
            ).fetchone()[0]
            if actual != len(items):
                raise ValueError(f"Expected {len(items)} exams, found {actual}")
            if connection.execute("PRAGMA foreign_key_check").fetchall():
                raise ValueError("Foreign key check failed")
    AUDIT.write_text(json.dumps({
        "checked_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "association_url": KAUCE_URL,
        "association_raw": str(KAUCE_RAW.relative_to(ROOT)).replace("\\", "/"),
        "association_sha256": KAUCE_SHA,
        "member_school_url": DONGGUK_URL,
        "member_school_raw": str(DONGGUK_RAW.relative_to(ROOT)).replace("\\", "/"),
        "member_school_sha256": DONGGUK_SHA,
        "qualifications": items,
        "exam_day": EXAM_DAY,
        "exam_time": "19:00",
        "registration_window": ["2026-10-19", "2026-11-02"],
        "exams": len(items),
        "imported": args.do_import,
        "limitation": "Only the two subjects named for Dongguk's 53rd session are linked. Association-wide date is not applied to its other registrations. Eligibility is limited to the listed university courses and qualified applicants.",
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "exams": len(items), "exam_day": EXAM_DAY}))


if __name__ == "__main__":
    main()
