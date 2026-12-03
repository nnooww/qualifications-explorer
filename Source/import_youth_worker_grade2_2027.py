"""Import 2027 youth worker grade-2 document-screening dates.

The 2027 grade-2 written and interview exams were replaced by document review.
The event's exam period represents that review, never a sit-down exam.
Run without flags for a source check; use ``--import`` for the DB update.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import fitz

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "catalog.sqlite3"
SNAPSHOT = ROOT / "raw/youth_worker_2027_grade2_notice_20261109.pdf"
AUDIT = ROOT / "audit_youth_worker_grade2_2027.json"
SOURCE_ID = "kywa-2027-youth-worker-grade2-review"
SOURCE_URL = "https://www.youth.go.kr/yworker/usr/info/notice/view.do?gongNum=608&pageIndex=1"
MIRROR_URL = "https://engrad.knou.ac.kr/bbs/yedu/2128/283310/download.do"
EXPECTED_SHA256 = "0febcb9fdb51bfa57d0006ef9ba44033762a46f2bdcafc576e099a9be564e16e"
KST = timezone(timedelta(hours=9))
TARGETS = (
    ("NP:청소년지도사", "청소년지도사"),
    ("QN:S:9751", "2급 청소년지도사"),
)
ROW = {
    "registration_start": "2027-02-15", "registration_end": "2027-03-02",
    "review_start": "2027-03-03", "review_end": "2027-03-12",
    "result_date": "2027-03-30", "result_time": "10:00",
    "review_method": "서류심사", "document_method": "등기우편",
    "exam_removed": "2급 필기·면접시험 폐지, 서류심사 대체",
}


def validated_row() -> dict:
    raw = SNAPSHOT.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED_SHA256:
        raise ValueError("Official youth-worker notice copy changed")
    with fitz.open(stream=raw, filetype="pdf") as pdf:
        if len(pdf) != 27:
            raise ValueError("Unexpected youth-worker notice page count")
        text = "\n".join(pdf[i].get_text() for i in (0, 3, 6, 7, 8, 11))
    squeezed = "".join(text.replace("\x01", "").split())
    for marker in (
        "공고제2026-13-53호", "2027년도청소년지도사2급자격검정시행계획공고",
        "2.15.(월)~3.2.(화)", "3.3.(수)~3.12.(금)", "3.30.(화)10:00",
        "서류심사", "2027.2.15.(월)09:00~3.2.(화)18:00",
    ):
        if marker not in squeezed:
            raise ValueError(f"Missing official date or route: {marker}")
    return ROW


def build_events(row: dict) -> list[dict]:
    events = []
    for index, (qid, name) in enumerate(TARGETS, 1):
        event = empty_event(f"{SOURCE_ID}:{index}", SOURCE_ID, index, name, row)
        event.update(
            source_record_id=f"KYWA:2026-13-53:{index}",
            source_record_url=SOURCE_URL,
            qualification_id=qid,
            qualification_type="국가전문자격",
            exam_title="2027년 청소년지도사 2급 서류심사",
            exam_kind="서류심사",
            round_label="2027년 2급",
            phase="unspecified", phase_raw="서류심사",
            schedule_year="2027", schedule_year_basis="official_announcement",
            registration_start=row["registration_start"],
            registration_end=row["registration_end"],
            online_registration_raw="2027-02-15 09:00 ~ 2027-03-02 18:00",
            online_registration_start=row["registration_start"],
            online_registration_end=row["registration_end"],
            exam_date_raw="서류 제출 및 심사 2027-03-03 ~ 2027-03-12 (등기우편)",
            exam_start=row["review_start"], exam_end=row["review_end"],
            result_date=row["result_date"],
        )
        events.append(event)
    return events


def import_row(connection: sqlite3.Connection, row: dict) -> None:
    for qid, expected_name in TARGETS:
        existing = connection.execute(
            "SELECT family,name,status FROM qualification WHERE id=?", (qid,)
        ).fetchone()
        if not existing or existing[0] != "national_professional" or existing[1] != expected_name:
            raise ValueError(f"Youth-worker catalog identity changed: {qid}")
    source = {
        "id": SOURCE_ID,
        "title": "2027년도 청소년지도사 2급 자격검정 시행계획 공고",
        "provider": "성평등가족부, 한국청소년활동진흥원",
        "source_url": SOURCE_URL,
        "raw_path": str(SNAPSHOT.relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": datetime.fromtimestamp(SNAPSHOT.stat().st_mtime, KST).isoformat(timespec="seconds"),
        "source_modified_at": "2026-11-09", "sha256": EXPECTED_SHA256,
        "rows": len(TARGETS),
    }
    with connection:
        upsert_source(connection, source)
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, build_events(row))
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise ValueError(f"Foreign-key violation: {violations[:3]}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DATABASE)
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    row = validated_row()
    if args.do_import:
        with sqlite3.connect(args.database, timeout=60) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            import_row(connection, row)
    args.audit_output.write_text(
        json.dumps({"source_url": SOURCE_URL, "mirror_url": MIRROR_URL,
                    "source_sha256": EXPECTED_SHA256, "published_on": "2026-11-09",
                    "qualification_ids": [qid for qid, _ in TARGETS],
                    "qualification_route": "2027년 2급은 필기·면접 없이 서류심사",
                    "event_count": len(TARGETS), "dates": row,
                    "imported": args.do_import}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({"imported": args.do_import, "events": len(TARGETS)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
