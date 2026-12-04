"""Import the officially announced 2027 architect qualification exam.

Run without flags to validate the archived notice. Pass ``--import`` to update
the catalog. The notice announces one exam on 2027-03-06; its expected-pass
announcement and final result have different dates, so only the final result
is stored in ``result_date``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import fitz

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "catalog.sqlite3"
SNAPSHOT = ROOT / "raw/architect_2027_official_20261204.pdf"
AUDIT = ROOT / "audit_architect_exam_2027.json"
SOURCE_ID = "molit-kira-architect-2027"
QUALIFICATION_ID = "NP:건축사"
SOURCE_URL = "https://www.kira.or.kr/jsp/main/01/01.jsp?ba_bbsId=BBS_00_NOTICE&ba_id=265704&mode=read"
MINISTRY_URL = "https://www.molit.go.kr/USR/BORD0201/m_82/DTL.jsp?id=N04_B&idx=270599"
ATTACHMENT_URL = "https://www.kira.or.kr/bbs/download.do?fId=26915995&dFlag=1"
EXPECTED_SHA256 = "59593f72b2973952ba49af3d49026554ecb5d6228b12c806586eeb323c2887a0"
KST = timezone(timedelta(hours=9))
DATES = {
    "registration_start": "2027-01-06",
    "registration_end": "2027-01-13",
    "exam_date": "2027-03-06",
    "expected_pass_announcement": "2027-04-23",
    "final_result": "2027-06-09",
}
REQUIRED_MARKERS = (
    "국토교통부공고제2026-1557호",
    "2027년도건축사자격시험시행계획공고",
    "2027.1.6.(수)09:00~1.13.(수)18:00",
    "2027.3.6.(토)",
    "2027.4.23.(금)",
    "2027.6.9.(수)",
)


def validate_notice() -> dict:
    raw = SNAPSHOT.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != EXPECTED_SHA256:
        raise ValueError(f"Architect notice SHA-256 changed: {digest}")
    with fitz.open(stream=raw, filetype="pdf") as pdf:
        if len(pdf) != 2:
            raise ValueError(f"Unexpected architect notice page count: {len(pdf)}")
        text = re.sub(r"\s+", "", pdf[0].get_text())
    for marker in REQUIRED_MARKERS:
        if marker not in text:
            raise ValueError(f"Architect notice marker missing: {marker}")
    return DATES.copy()


def build_event(dates: dict) -> dict:
    raw = {
        "notice": "국토교통부 공고 제2026-1557호",
        "published_on": "2026-12-04",
        "dates": dates,
        "result_date_meaning": "최종합격자 발표; 합격예정자 발표는 2027-04-23",
        "exam_location": "2027-02-12 별도 공고 예정",
    }
    event = empty_event(f"{SOURCE_ID}:1", SOURCE_ID, 1, "건축사", raw)
    event.update(
        source_record_id="MOLIT-2026-1557",
        source_record_url=SOURCE_URL,
        qualification_id=QUALIFICATION_ID,
        qualification_type="국가전문자격",
        exam_title="2027년도 건축사 자격시험",
        exam_kind="건축사 자격시험",
        round_label="2027년도",
        phase="unspecified",
        phase_raw="건축사 자격시험",
        schedule_year="2027",
        schedule_year_basis="official_announcement",
        registration_start=dates["registration_start"],
        registration_end=dates["registration_end"],
        online_registration_raw="2027-01-06 09:00 ~ 2027-01-13 18:00",
        online_registration_start=dates["registration_start"],
        online_registration_end=dates["registration_end"],
        exam_date_raw="2027.3.6.(토)",
        exam_start=dates["exam_date"],
        exam_end=dates["exam_date"],
        exam_start_time="09:00",
        result_date=dates["final_result"],
    )
    return event


def import_event(connection: sqlite3.Connection, dates: dict) -> dict:
    identity = connection.execute(
        "SELECT family, name FROM qualification WHERE id=?", (QUALIFICATION_ID,)
    ).fetchone()
    if identity != ("national_professional", "건축사"):
        raise ValueError(f"Architect qualification identity changed: {identity}")
    duplicate = connection.execute(
        """SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=?
           AND source_id<>?""",
        (QUALIFICATION_ID, dates["exam_date"], SOURCE_ID),
    ).fetchone()
    if duplicate:
        raise ValueError(f"Architect exam already recorded by another source: {duplicate[0]}")
    total_before = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
    old_source_count = connection.execute(
        "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,)
    ).fetchone()[0]
    source = {
        "id": SOURCE_ID,
        "title": "2027년도 건축사 자격시험 시행계획 공고",
        "provider": "국토교통부, 대한건축사협회",
        "source_url": SOURCE_URL,
        "raw_path": str(SNAPSHOT.relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": datetime.fromtimestamp(SNAPSHOT.stat().st_mtime, KST).isoformat(timespec="seconds"),
        "source_modified_at": "2026-12-04",
        "sha256": EXPECTED_SHA256,
        "rows": 1,
    }
    with connection:
        upsert_source(connection, source)
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.execute(INSERT_EVENT, build_event(dates))
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise ValueError(f"Foreign-key violation: {violations[:3]}")
        total_after = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
        if total_after != total_before - old_source_count + 1:
            raise ValueError("Unexpected exam event count change")
    return {"events_before": total_before, "events_after": total_after,
            "replaced_source_events": old_source_count, "unrelated_events_unchanged": True}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DATABASE)
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    dates = validate_notice()
    outcome = None
    if args.do_import:
        with sqlite3.connect(args.database, timeout=60) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            outcome = import_event(connection, dates)
    audit = {
        "source_url": SOURCE_URL, "ministry_url": MINISTRY_URL,
        "attachment_url": ATTACHMENT_URL, "source_sha256": EXPECTED_SHA256,
        "published_on": "2026-12-04", "qualification_id": QUALIFICATION_ID,
        "event_count": 1, "dates": dates,
        "result_date_meaning": "final result (expected-pass announcement is 2027-04-23)",
        "imported": args.do_import, "outcome": outcome,
    }
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "qualification": QUALIFICATION_ID,
                      "event_count": 1, "outcome": outcome}, ensure_ascii=False))


if __name__ == "__main__":
    main()
