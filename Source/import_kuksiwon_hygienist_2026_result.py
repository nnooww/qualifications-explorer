"""Import the 2026 위생사 national exam and its 2026-12-09 result day.

The exam has passed; the scheduled final result remains ahead as of 2026-12-05.
Validate the archived Kuksiwon profession schedule by default. Pass --import
to update a catalog explicitly.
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

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "catalog.sqlite3"
AUDIT = ROOT / "audit_kuksiwon_hygienist_2026_result.json"
RAW = ROOT / "raw/kuksiwon_hygienist_2026_20261205.html"
RAW_SHA256 = "6c64c83a89db8825b978772a10a5c2b79464dbe8c40318c5258325d020690613"
SOURCE_URL = "https://www.kuksiwon.or.kr/subcnt/c_2021/1/view.do?itm_seq=21&seq=7"
SOURCE_ID = "kuksiwon-hygienist-2026-result"
QID = "NP:위생사"
NAME = "위생사"
BODY = "한국보건의료인국가시험원"
KST = timezone(timedelta(hours=9))


def validate_source() -> str:
    raw = RAW.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != RAW_SHA256:
        raise ValueError(f"Official Kuksiwon archive SHA-256 changed: {digest}")
    text = re.sub(r"\s+", " ", BeautifulSoup(raw, "html.parser").get_text(" ", strip=True))
    for label, pattern in {
        "qualification": r"위생사 시험일정 표로 구분,일정,비고 정보 제공",
        "registration": r"인터넷 접수\s*:\s*2026\.\s*8\.\s*25\.\(화\)\s*~\s*9\.\s*1\.\(화\)",
        "exam": r"시험시행 일시\s*-\s*2026\.\s*11\.\s*21\.\(토\)",
        "final result": r"최종합격자 발표 일시\s*-\s*2026\.\s*12\.\s*9\.\(수\)",
    }.items():
        if not re.search(pattern, text):
            raise ValueError(f"Official Kuksiwon {label} changed")
    return text


def build_events() -> list[dict]:
    validate_source()
    event = empty_event(
        f"{SOURCE_ID}:1", SOURCE_ID, 1, NAME,
        {"official_page_sha256": RAW_SHA256, "exam_already_held": True,
         "future_milestone": "final_result_2026-12-09"},
    )
    event.update(
        source_record_id="KUKSIWON-2026-HYGIENIST",
        source_record_url=SOURCE_URL,
        qualification_id=QID,
        qualification_type="국가전문자격",
        exam_title="2026년도 위생사 국가시험 필기",
        exam_kind="국가시험",
        round_label="2026년도",
        phase="written",
        phase_raw="필기시험",
        schedule_year="2026",
        schedule_year_basis="official_kuksiwon_profession_schedule",
        registration_start="2026-08-25",
        registration_end="2026-09-01",
        online_registration_raw="2026. 8. 25.(화) ~ 9. 1.(화)",
        online_registration_start="2026-08-25",
        online_registration_end="2026-09-01",
        exam_date_raw="2026. 11. 21.(토)",
        exam_start="2026-11-21",
        exam_end="2026-11-21",
        result_date="2026-12-09",
    )
    return [event]


def verify_catalog(connection: sqlite3.Connection, events: list[dict]) -> None:
    identity = connection.execute(
        "SELECT family,name,managing_body FROM qualification WHERE id=?", (QID,),
    ).fetchone()
    if identity != ("national_professional", NAME, BODY):
        raise ValueError(f"Kuksiwon qualification identity changed: {identity}")
    for event in events:
        duplicate = connection.execute(
            """SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=?
               AND source_id<>?""",
            (QID, event["exam_start"], SOURCE_ID),
        ).fetchone()
        if duplicate:
            raise ValueError(f"Exam already recorded by another source: {duplicate[0]}")


def import_events(connection: sqlite3.Connection, events: list[dict]) -> dict:
    verify_catalog(connection, events)
    before = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
    old = connection.execute("SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,)).fetchone()[0]
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "2026년도 위생사 국가시험 공식 일정",
            "provider": BODY,
            "source_url": SOURCE_URL,
            "raw_path": str(RAW.relative_to(ROOT)).replace("\\", "/"),
            "retrieved_at_kst": datetime.fromtimestamp(RAW.stat().st_mtime, KST).isoformat(timespec="seconds"),
            "source_modified_at": None,
            "sha256": RAW_SHA256,
            "rows": len(events),
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, events)
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("Foreign-key violation after 위생사 import")
        after = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
        if after != before - old + len(events):
            raise ValueError("Unexpected event count after 위생사 import")
    return {"events_before": before, "events_after": after, "replaced_source_events": old}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DATABASE)
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    events = build_events()
    if args.do_import:
        with sqlite3.connect(args.database, timeout=60) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            outcome = import_events(connection, events)
    else:
        with sqlite3.connect(f"file:{args.database}?mode=ro", uri=True) as connection:
            verify_catalog(connection, events)
        outcome = None
    audit = {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "qualification_id": QID,
        "source_id": SOURCE_ID,
        "official_source_url": SOURCE_URL,
        "official_archive": {"path": str(RAW.relative_to(ROOT)).replace("\\", "/"), "sha256": RAW_SHA256},
        "events": [{key: event[key] for key in (
            "id", "phase", "registration_start", "registration_end",
            "exam_start", "exam_end", "result_date", "source_record_url",
        )} for event in events],
        "import_applied": args.do_import,
        "import_outcome": outcome,
        "note": "시험은 2026-11-21 종료됐으며 국시원 직종별 공식 일정에 최종발표 2026-12-09가 남아 있습니다.",
    }
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"events": len(events), "import_applied": args.do_import, "outcome": outcome}, ensure_ascii=False))


if __name__ == "__main__":
    main()
