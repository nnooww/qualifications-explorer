"""Import two published WTA international instructor exam stages from pinned PDFs."""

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
QUALIFICATION_ID = "P:2019-003621"
IDENTITY = ROOT / "raw/wta_private_qual_identity_82562_20261125.jpg"
IDENTITY_SHA = "c14beadcb08002c37e2e39cb3f42942ef21950dc95ee4bf3b394220f15eb68a7"
SOURCES = [
    {
        "id": "wta-international-instructor-3-oral-2026",
        "title": "국기원 세계태권도연수원 제243기 3급 국제태권도사범 자격 모집요강",
        "url": "https://wta.kukkiwon.or.kr/kr/notice/detail?topMenuid=91&menuid=92&id=1567&page=1",
        "path": ROOT / "raw/wta_notice_1567_90406_20261125.pdf",
        "sha": "4520493e1eb9003baed7cd1776ec8301c4699b7c2dffa78905a832913a1211d6",
        "record_id": "243:3:oral:2026-12-12",
        "markers": ["제243기", "2026. 12. 12.(토) 09:30", "수료자", "자격시험"],
        "date": "2026-12-12",
        "time": "09:30",
        "title_event": "국제태권도사범자격 3급 제243기 구술 자격시험, 수료자 및 재응시자 대상",
        "phase": "practical",
        "phase_raw": "구술 자격시험",
        "exam_location": "태권도원, 전북 무주",
        "result_date": "2026-12-18",
        "registration_start": None,
        "registration_end": None,
        "registration_note": "수료자와 재응시자 대상, 재응시 접수는 2026-10-23~10-29",
        "kind": "집합연수 수료 후 자격시험",
        "basis": "official_issuer_243rd_course_recruitment_pdf",
    },
    {
        "id": "wta-international-instructor-theory-2026-dec",
        "title": "국기원 세계태권도연수원 2026년 교육 및 연수 연간일정표",
        "url": "https://wta.kukkiwon.or.kr/kr/notice/detail?topMenuid=91&menuid=92&id=1539&page=1",
        "path": ROOT / "raw/wta_notice_1539_88412_20261125.pdf",
        "sha": "cf599685f670d959a56b8ac42b23aaba33714d52ae7712ccca73aede97f96bb3",
        "record_id": "2026-12:grade1-2-3:online-theory",
        "markers": ["[12월]제74기 1·2급 / 제77기 3급 사범 이론 온라인시험", "12.15.(화)~12.17.(목)", "시험일 12.23.(수)"],
        "date": "2026-12-23",
        "time": None,
        "title_event": "국제태권도사범자격 1급, 2급, 3급 온라인 이론시험, 12월 회차",
        "phase": "written",
        "phase_raw": "사범 이론 온라인시험",
        "exam_location": "온라인",
        "result_date": "2026-12-28",
        "registration_start": "2026-12-15",
        "registration_end": "2026-12-17",
        "registration_note": "2026-12-15~12-17",
        "kind": "온라인 이론시험",
        "basis": "official_issuer_2026_annual_calendar_pdf",
    },
]


def pinned(path: Path, sha: str) -> bytes:
    data = path.read_bytes()
    actual = hashlib.sha256(data).hexdigest()
    if actual != sha:
        raise ValueError(f"Pinned raw source changed: {path}: {actual}")
    return data


def verified_events(connection: sqlite3.Connection) -> tuple[dict, list[dict]]:
    row = connection.execute(
        "SELECT id,name,grade,managing_body,registration_number,status,family "
        "FROM qualification WHERE id=?", (QUALIFICATION_ID,)
    ).fetchone()
    identity = dict(row) if row else None
    expected = {
        "id": QUALIFICATION_ID, "name": "국제태권도사범자격", "grade": "1급,2급,3급",
        "managing_body": "국기원", "registration_number": "2019-003621",
        "status": "등록완료", "family": "private",
    }
    if identity != expected:
        raise ValueError(f"PQI catalog identity changed: {identity!r}")
    pinned(IDENTITY, IDENTITY_SHA)
    # The pinned official image visibly lists 국제태권도사범, 1급/2급/3급,
    # registration 2019-003621 and issuer 국기원.
    events = []
    for source_row, source in enumerate(SOURCES, 1):
        doc = fitz.open(stream=pinned(source["path"], source["sha"]), filetype="pdf")
        full_text = "\n".join(page.get_text() for page in doc)
        for marker in source["markers"]:
            if marker not in full_text:
                raise ValueError(f"Missing {marker!r} in {source['path'].name}")
        event = empty_event(
            f"{source['id']}:{source['record_id']}", source["id"], source_row,
            "국제태권도사범자격", {"source_text_markers": source["markers"], "registration_note": source["registration_note"]},
        )
        event.update(
            source_record_id=source["record_id"],
            source_record_url=source["url"],
            qualification_id=QUALIFICATION_ID,
            qualification_type="등록민간자격",
            exam_title=source["title_event"],
            exam_kind=source["kind"],
            phase=source["phase"],
            phase_raw=source["phase_raw"],
            schedule_year="2026",
            schedule_year_basis=source["basis"],
            registration_start=source["registration_start"],
            registration_end=source["registration_end"],
            online_registration_raw=source["registration_note"] if source["registration_start"] else None,
            online_registration_start=source["registration_start"],
            online_registration_end=source["registration_end"],
            exam_date_raw=source["date"],
            exam_start=source["date"],
            exam_end=source["date"],
            exam_start_time=source["time"],
            exam_location=source["exam_location"],
            result_date=source["result_date"],
        )
        events.append(event)
    return identity, events


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    with sqlite3.connect(args.database, timeout=30) as connection:
        connection.row_factory = sqlite3.Row
        identity, events = verified_events(connection)
        if args.do_import:
            connection.execute("PRAGMA foreign_keys=ON")
            with connection:
                for source, event in zip(SOURCES, events, strict=True):
                    upsert_source(connection, {
                        "id": source["id"], "title": source["title"], "provider": "국기원 세계태권도연수원",
                        "source_url": source["url"], "raw_path": str(source["path"].relative_to(ROOT)).replace("\\", "/"),
                        "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
                        "source_modified_at": None, "sha256": source["sha"], "rows": 1,
                    })
                    connection.execute("DELETE FROM exam_event WHERE source_id=?", (source["id"],))
                    connection.execute(INSERT_EVENT, event)
    audit = {
        "checked_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "qualification": identity,
        "official_identity_url": "https://wta.kukkiwon.or.kr/kr/notice/detail?topMenuid=91&menuid=92&id=1531&page=1",
        "official_identity_raw_path": str(IDENTITY.relative_to(ROOT)).replace("\\", "/"),
        "official_identity_sha256": IDENTITY_SHA,
        "published_future_exam_events": len(events),
        "events": [
            {"date": s["date"], "title": s["title_event"], "source_url": s["url"],
             "raw_path": str(s["path"].relative_to(ROOT)).replace("\\", "/"), "sha256": s["sha"]}
            for s in SOURCES
        ],
        "limitations": "These are distinct stages of the same registered qualification. The 12 December oral exam is limited to eligible course completers and repeat examinees. The 23 December online theory exam has grade-specific sessions but the annual calendar does not publish individual start times. Training dates are not counted as exam dates.",
        "imported": args.do_import,
    }
    (ROOT / "audit_wta_international_instructor_2026.json").write_text(
        json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps({"imported": args.do_import, "qualification": QUALIFICATION_ID, "events": len(events)}))


if __name__ == "__main__":
    main()
