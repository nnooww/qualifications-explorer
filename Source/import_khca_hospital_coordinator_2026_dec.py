"""Import the future 92nd hospital coordinator exam from the issuer schedule image."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
IMAGE = ROOT / "raw" / "private_b_khca_2026_schedule_20261125.jpg"
HTML = ROOT / "raw" / "private_b_khca_2026_schedule_notice_20261125.html"
AUDIT = ROOT / "audit_khca_hospital_coordinator_2026_dec.json"
SOURCE_ID = "khca-hospital-coordinator-2026-dec-r92"
SOURCE_URL = "https://www.khca.or.kr/community/notice.asp?idx=6125&mode=view"
IMAGE_URL = "https://www.khca.or.kr/upload/board/2026-1.jpg"
PQI_URL = "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=84725"
QUALIFICATION_ID = "P:2021-002870"
ISSUER = "대한병원코디네이터협회"
EXPECTED_IMAGE_SHA256 = "bbf0233eccbf8ec7a03b0d55cef4dd66325de17803c437a0af16a9e7d63107dc"
EXPECTED_HTML_SHA256 = "af7c8ac8f872786714401e98600316e546cc53a59d4acbf89eb7a0bf7aaf7663"


def official_row() -> dict:
    if hashlib.sha256(IMAGE.read_bytes()).hexdigest() != EXPECTED_IMAGE_SHA256:
        raise ValueError("Official KHCA schedule image changed; review before import")
    html = HTML.read_bytes()
    if hashlib.sha256(html).hexdigest() != EXPECTED_HTML_SHA256:
        raise ValueError("Official KHCA notice changed; review before import")
    page = BeautifulSoup(html, "html.parser")
    if "2026년 자격시험 일정 안내" not in page.get_text(" ", strip=True):
        raise ValueError("KHCA notice title missing")
    image = page.find("img", src="/upload/board/2026-1.jpg")
    if image is None:
        raise ValueError("KHCA notice does not point to reviewed schedule image")
    # Transcribed from the hash-pinned official image: hospital coordinator row 92.
    row = {
        "round": 92, "registration_start": "2026-11-09",
        "registration_end": "2026-11-20", "exam_start": "2026-12-06",
        "result_date": "2026-12-14",
    }
    if not (date.fromisoformat(row["registration_start"])
            < date.fromisoformat(row["registration_end"])
            < date.fromisoformat(row["exam_start"])
            < date.fromisoformat(row["result_date"])):
        raise ValueError("KHCA date order is invalid")
    return row


def catalog_identity(connection: sqlite3.Connection) -> dict:
    connection.row_factory = sqlite3.Row
    found = connection.execute(
        "SELECT id,name,family,managing_body,status,registration_number "
        "FROM qualification WHERE id=?", (QUALIFICATION_ID,),
    ).fetchone()
    identity = dict(found) if found else None
    expected = {
        "id": QUALIFICATION_ID, "name": "병원코디네이터",
        "family": "private", "managing_body": ISSUER,
        "status": "등록완료", "registration_number": "2021-002870",
    }
    if identity != expected:
        raise ValueError(f"PQI identity changed: {identity}")
    return identity


def build_event(row: dict, identity: dict) -> dict:
    event = empty_event(f"{SOURCE_ID}:92", SOURCE_ID, 1, identity["name"], row)
    event.update(
        source_record_id="2026:92", source_record_url=SOURCE_URL,
        qualification_id=identity["id"], qualification_type="등록민간자격",
        exam_title="제92회 병원코디네이터 자격시험",
        exam_kind="정기시험", round_label="제92회",
        phase="unspecified", phase_raw="시험",
        schedule_year="2026", schedule_year_basis="official_issuer_schedule_image",
        registration_start=row["registration_start"],
        registration_end=row["registration_end"],
        online_registration_raw=f"{row['registration_start']}~{row['registration_end']}",
        online_registration_start=row["registration_start"],
        online_registration_end=row["registration_end"],
        exam_date_raw=row["exam_start"],
        exam_start=row["exam_start"], exam_end=row["exam_start"],
        result_date=row["result_date"],
    )
    return event


def import_event(connection: sqlite3.Connection, event: dict) -> None:
    source = {
        "id": SOURCE_ID,
        "title": "대한병원코디네이터협회 2026년 자격시험 일정, 제92회",
        "provider": ISSUER, "source_url": SOURCE_URL,
        "raw_path": str(IMAGE.relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "source_modified_at": None, "sha256": EXPECTED_IMAGE_SHA256, "rows": 1,
    }
    connection.execute("PRAGMA foreign_keys = ON")
    with connection:
        upsert_source(connection, source)
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.execute(INSERT_EVENT, event)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    row = official_row()
    with sqlite3.connect(args.database, timeout=30) as connection:
        identity = catalog_identity(connection)
        event = build_event(row, identity)
        if args.do_import:
            import_event(connection, event)
    AUDIT.write_text(json.dumps({
        "qualification_id": QUALIFICATION_ID, "pqi_registration_number": "2021-002870",
        "pqi_url": PQI_URL, "source_url": SOURCE_URL, "image_url": IMAGE_URL,
        "image_sha256": EXPECTED_IMAGE_SHA256, "notice_sha256": EXPECTED_HTML_SHA256,
        "transcribed_from_image": row,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": 1, "exam_start": row["exam_start"]}))


if __name__ == "__main__":
    main()
