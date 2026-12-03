"""Import two issuer-announced same-day hospital-accompaniment course exams."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw" / "kyopyeong_hospital_accompany_dec2026_20261203.html"
AUDIT = ROOT / "audit_kyopyeong_hospital_dec2026.json"
URL = "https://www.kyopyeong.com/board_list_detail.php?idx=29"
SHA256 = "14d7e034a673b5870013301a6eb8a9a1cbad29c86356d65b2d31786b2ce7a989"
SOURCE_ID = "kyopyeong-hospital-accompany-2026-december"
QUALIFICATION_ID = "P:2023-002556"
KST = timezone(timedelta(hours=9))
DAYS = ("2026-12-16", "2026-12-19")


def official_days() -> tuple[str, str]:
    raw = RAW.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SHA256:
        raise ValueError("Official course notice changed; review before import")
    text = BeautifulSoup(raw, "html.parser").get_text(" ", strip=True)
    for marker in (
        "2026-11-27", "12월 16일(수)", "12월 19일(토)",
        "아침에 배우고, 시험 보고, 그날 바로 자격증까지 받아 가세요",
        "생활지원사 + 병원동행매니저", "시험 후 자격증 당일 발급",
        "구리시 갈매중앙로 89-5",
    ):
        if marker not in text:
            raise ValueError(f"Official course exam evidence missing: {marker}")
    return DAYS


def catalog_identity(connection: sqlite3.Connection) -> None:
    row = connection.execute(
        "SELECT name,family,status,managing_body,registration_number "
        "FROM qualification WHERE id=?", (QUALIFICATION_ID,),
    ).fetchone()
    if row != ("병원동행매니저", "private", "등록완료", "(주)한국교육평가개발원", "2023-002556"):
        raise ValueError(f"PQI issuer/registration mismatch: {row}")
    acquisition = connection.execute(
        "SELECT annual_reported_count FROM private_acquisition_evidence "
        "WHERE qualification_id=? AND period_year=2025", (QUALIFICATION_ID,),
    ).fetchone()
    if not acquisition or acquisition[0] <= 1000:
        raise ValueError("Published 2025 acquisition count no longer proves above 1,000")


def events() -> list[dict]:
    rows: list[dict] = []
    for index, day in enumerate(official_days(), 1):
        item = empty_event(f"{SOURCE_ID}:{day}", SOURCE_ID, index,
                           "병원동행매니저", {})
        item.update(
            source_record_id=f"course-{day}", source_record_url=URL,
            qualification_id=QUALIFICATION_ID, qualification_type="등록민간자격",
            exam_title=f"{day} 구리 병원동행매니저 집체교육 후 자격시험",
            exam_kind="교육과정 연계 검정", round_label=f"{day} 집체교육",
            phase="unspecified", phase_raw="과정별 자격시험",
            schedule_year="2026", schedule_year_basis="official_issuer_course_exam_notice",
            exam_date_raw=day, exam_start=day, exam_end=day,
            result_date=day, exam_location="경기 구리시 갈매중앙로 89-5 리첸타워 6층",
            notes="집체교육 후 당일 시험 및 자격증 발급. 별도 원서접수 시작·마감일은 공지에 없음.",
        )
        rows.append(item)
    return rows


def apply(connection: sqlite3.Connection, rows: list[dict]) -> None:
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID, "title": "2026년 12월 병원동행매니저 집체교육 자격시험",
            "provider": "(주)한국교육평가개발원", "source_url": URL,
            "raw_path": str(RAW.relative_to(ROOT)).replace("\\", "/"),
            "retrieved_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
            "source_modified_at": "2026-11-27", "sha256": SHA256, "rows": len(rows),
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    rows = events()
    with sqlite3.connect(args.database, timeout=30) as connection:
        catalog_identity(connection)
        if args.do_import:
            apply(connection, rows)
    AUDIT.write_text(json.dumps({
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "qualification_id": QUALIFICATION_ID,
        "official_url": URL, "raw_sha256": SHA256,
        "events": [{"exam_date": day, "result_or_issuance_date": day} for day in DAYS],
        "registration_limit": "Only a first-come phone/messenger application is published; no dated registration window.",
        "exam_mode": "Exam occurs after issuer's one-day in-person course, not a general nationwide exam.",
        "imported": args.do_import,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(rows)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
