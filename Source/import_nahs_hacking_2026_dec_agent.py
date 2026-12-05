"""Import the issuer's fourth 2026 hacking-security grade-2 round.

Default mode validates frozen official sources and catalog read-only.
Pass --import to insert one combined written/practical round.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sqlite3

from bs4 import BeautifulSoup

from audit_nahs_hacking_2026_dec_agent import (
    AUDIT, ISSUER, PROFILE_URL, PQI_URL, QID, ROOT, SCHEDULE_URL,
    pqi_evidence, schedule_round,
)
from build_exam_events import INSERT_EVENT, empty_event, upsert_source


SOURCE_ID = "nahs-hacking-grade2-2026-round4-20261206"


def frozen_text(source: dict) -> str:
    body = (ROOT / source["raw_path"]).read_bytes()
    if len(body) != source["bytes"] or hashlib.sha256(body).hexdigest() != source["sha256"]:
        raise ValueError(f"Frozen official source changed: {source['raw_path']}")
    return body.decode(source["encoding"], errors="replace")


def checked_audit() -> tuple[dict, dict]:
    audit = json.loads(AUDIT.read_text("utf-8"))
    if (audit["qualification_id"], audit["issuer"], audit["registration_number"],
            audit["accreditation"]) != (
            QID, ISSUER, QID[2:], "등록 민간자격 (2급 포함)"):
        raise ValueError("Wrong hacking-security registration or accreditation")
    for key, url in (
        ("issuer_schedule", SCHEDULE_URL),
        ("issuer_profile", PROFILE_URL),
        ("pqi_source", PQI_URL),
    ):
        if audit[key]["url"] != url:
            raise ValueError(f"Wrong official source URL: {key}")
    round4 = schedule_round(frozen_text(audit["issuer_schedule"]))
    if round4 != audit["fourth_round"]:
        raise ValueError("Issuer annual calendar changed from audit")
    profile = BeautifulSoup(frozen_text(audit["issuer_profile"]), "html.parser").get_text(" ", strip=True)
    if not all(x in profile for x in ("해킹보안전문가 2급", QID[2:], "(사)한국해킹보안협회")):
        raise ValueError("Issuer profile identity changed")
    if pqi_evidence(frozen_text(audit["pqi_source"])) != audit["pqi_acquisition_evidence"]:
        raise ValueError("PQI proof changed from audit")
    return audit, round4


def make_event(round4: dict) -> dict:
    event = empty_event(
        f"{SOURCE_ID}:{QID[2:]}:4", SOURCE_ID, 4, "해킹보안전문가",
        {"official_cells": round4["official_cells"], "grade": "2급",
         "phases": round4["phases"], "ongoing_grades_excluded":
         round4["ongoing_grades_excluded"]},
    )
    event.update(
        source_record_id=f"{QID[2:]}:2026:4:2급",
        source_record_url=SCHEDULE_URL,
        qualification_id=QID,
        qualification_type="등록민간자격",
        exam_title="2026년 제4회 해킹보안전문가 2급 필기 및 실기",
        exam_kind="정기시험",
        round_label="제4회 2급",
        phase="unspecified",
        phase_raw="필기 및 실기",
        schedule_year="2026",
        schedule_year_basis="official_issuer_calendar",
        registration_start=round4["registration_start"],
        registration_end=round4["registration_end"],
        exam_date_raw=round4["official_cells"][1],
        exam_start=round4["exam_date"],
        exam_end=round4["exam_date"],
        result_date=round4["result_date"],
    )
    return event


def verify_catalog(connection: sqlite3.Connection, event: dict) -> None:
    identity = connection.execute(
        "SELECT name,managing_body,status,registration_number,accredited,grade_accredited "
        "FROM qualification WHERE id=?", (QID,),
    ).fetchone()
    if identity != ("해킹보안전문가", ISSUER, "등록완료", QID[2:], "등록", "N"):
        raise ValueError(f"Catalog identity changed: {identity}")
    other = connection.execute(
        "SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=? "
        "AND source_id<>? LIMIT 1",
        (QID, event["exam_start"], SOURCE_ID),
    ).fetchone()
    if other:
        raise ValueError(f"Fourth round already saved by another source: {other[0]}")


def import_event(connection: sqlite3.Connection, audit: dict, event: dict) -> None:
    verify_catalog(connection, event)
    connection.execute("PRAGMA foreign_keys=ON")
    source = audit["issuer_schedule"]
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "한국해킹보안협회 2026년 해킹보안전문가 2급 연간 일정",
            "provider": ISSUER,
            "source_url": SCHEDULE_URL,
            "raw_path": source["raw_path"],
            "retrieved_at_kst": audit["checked_at_kst"],
            "source_modified_at": None,
            "sha256": source["sha256"],
            "rows": 1,
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.execute(INSERT_EVENT, event)
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("Hacking-security import violates catalog foreign keys")
    count = connection.execute(
        "SELECT count(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,),
    ).fetchone()[0]
    if count != 1:
        raise ValueError(f"Expected one saved round, got {count}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    audit, round4 = checked_audit()
    event = make_event(round4)
    if args.do_import:
        with sqlite3.connect(args.database, timeout=30) as connection:
            import_event(connection, audit, event)
    else:
        with sqlite3.connect(f"file:{args.database.resolve()}?mode=ro", uri=True) as connection:
            verify_catalog(connection, event)
    print(json.dumps({
        "imported": args.do_import, "qualification_id": QID, "grade": "2급",
        "exam_date": event["exam_start"], "result_date": event["result_date"],
        "cumulative_unique_over_1000_proven": False,
    }, ensure_ascii=True))


if __name__ == "__main__":
    main()
