"""Import the confirmed 2029 school-year CSAT dates from the education ministry.

The ministry announced the exam and score-release dates on 2026-08-18. Its
announcement does not specify the application period, so those fields stay
empty. The attached HWPX is pinned by SHA-256 and checked before import.

Run ``python import_csat_2029_20261203.py --database COPY.sqlite3 --import``.
The import changes only its own source and event and is safe to rerun.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zipfile import ZipFile

import requests

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
DEFAULT_DATABASE = ROOT / "catalog.sqlite3"
RAW_PATH = ROOT / "raw" / "public_csat_2029_release.hwpx"
DOCUMENT_URL = (
    "https://www.moe.go.kr/boardCnts/fileDown.do?"
    "fileSeq=7ae7af8fd5e2a843e078b5e5171d1f81&m=020402&s=moe"
)
NOTICE_URL = (
    "https://www.moe.go.kr/boardCnts/viewRenew.do?"
    "boardID=294&boardSeq=106921&lev=0&m=020402&opType=N"
)
DOCUMENT_SHA256 = "f08214aa27e3ce1e3c49646cd0a6834632bb4a1c1ad875c999878b01304e44c4"
SOURCE_ID = "public-2029-csat-date"
QUALIFICATION_ID = "PUBLIC:csat"
EVENT_ID = f"{SOURCE_ID}:{QUALIFICATION_ID}:2028-11-16"
KST = timezone(timedelta(hours=9))


def verify_official_document() -> str:
    """Download if necessary, then verify the pinned official announcement."""
    RAW_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not RAW_PATH.exists():
        response = requests.get(DOCUMENT_URL, timeout=30)
        response.raise_for_status()
        RAW_PATH.write_bytes(response.content)

    raw = RAW_PATH.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != DOCUMENT_SHA256:
        raise ValueError(f"Education ministry attachment changed: {DOCUMENT_URL}")

    with ZipFile(RAW_PATH) as document:
        section = document.read("Contents/section0.xml").decode("utf-8")
    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", section)))
    expected = (
        r"2029학년도 수능 시행일\s*:\s*2028년 11월 16일",
        r"2029학년도 수능 성적 통지일\s*:\s*2028년 12월 8일",
    )
    if not all(re.search(pattern, text) for pattern in expected):
        raise ValueError("Pinned document does not confirm the two CSAT dates")
    return digest


def import_into(connection: sqlite3.Connection, digest: str) -> None:
    connection.execute("PRAGMA foreign_keys=ON")
    row = connection.execute(
        "SELECT family,name FROM qualification WHERE id=?", (QUALIFICATION_ID,)
    ).fetchone()
    if row is None or tuple(row) != ("public_certification", "대학수학능력시험"):
        raise ValueError("The public CSAT qualification is missing or has changed")

    event = empty_event(
        EVENT_ID,
        SOURCE_ID,
        1,
        "대학수학능력시험",
        {
            "official_source": NOTICE_URL,
            "official_document": DOCUMENT_URL,
            "verified_as_of": "2026-12-03",
            "registration_note": "교육부 발표에 원서접수 기간 없음",
            "exam_date": "2028-11-16",
            "result_date": "2028-12-08",
        },
    )
    event.update(
        source_record_id=f"{SOURCE_ID}:1:2028-11-16",
        source_record_url=NOTICE_URL,
        qualification_id=QUALIFICATION_ID,
        qualification_type="공공 능력시험",
        exam_title="2029학년도 대학수학능력시험",
        exam_kind="2029학년도",
        round_label="2029학년도",
        phase="unspecified",
        phase_raw="시험",
        schedule_year="2028",
        schedule_year_basis="official_announcement",
        exam_date_raw="2028-11-16",
        exam_start="2028-11-16",
        exam_end="2028-11-16",
        result_date="2028-12-08",
    )
    with connection:
        connection.execute(
            "UPDATE qualification SET grade=?, overview=? WHERE id=?",
            ("대입", "대학 입학을 위한 국가 시험입니다. 학년도별 시험일과 성적 통지일은 교육부 발표를 기준으로 표시합니다.", QUALIFICATION_ID),
        )
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "2029학년도 대학수학능력시험 시행일 발표",
            "provider": "교육부",
            "source_url": NOTICE_URL,
            "raw_path": "raw/public_csat_2029_release.hwpx",
            "retrieved_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
            "source_modified_at": "2026-08-18",
            "sha256": digest,
            "rows": 1,
        })
        connection.execute("DELETE FROM exam_event WHERE id=?", (EVENT_ID,))
        connection.execute(INSERT_EVENT, event)
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise ValueError(f"Broken foreign keys: {violations[:3]}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DEFAULT_DATABASE)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    digest = verify_official_document()
    if not args.do_import:
        print("Verified official 2029 CSAT announcement; add --import to write one event")
        return
    with sqlite3.connect(args.database) as connection:
        import_into(connection, digest)
    print(f"Imported {EVENT_ID}")


if __name__ == "__main__":
    main()
