"""Import the official 126th 한자실력급수 result milestone.

The exam ended on 2026-11-21, while its result is announced on 2026-12-17.
Run without flags to validate the archived official calendar and write an audit;
use ``--import`` to apply the single event to a catalog.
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
AUDIT = ROOT / "audit_hanja114_2026_result.json"
RAW_PATH = ROOT / "raw/hanja114_exam_calendar_20261205.html"
RAW_SHA256 = "e7b3d077a892b3fec7ca8c49b9d4fd60e40b014c38696001cdca9f611be5d01a"
SOURCE_URL = "https://www.hanja114.org/common/intro/examInfoList.do"
SOURCE_ID = "hanja114-2026-round126-result"
QID = "P:2008-0118"
NAME = "한자실력급수"
BODY = "(사)한자교육진흥회"
KST = timezone(timedelta(hours=9))


def official_row() -> list[str]:
    raw = RAW_PATH.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != RAW_SHA256:
        raise ValueError(f"Official calendar SHA-256 changed: {digest}")
    soup = BeautifulSoup(raw, "html.parser")
    rows = [tr for tr in soup.find_all("tr") if re.search(r"\b126회\b", tr.get_text(" ", strip=True))]
    if len(rows) != 1:
        raise ValueError(f"Expected one official 126th round row; found {len(rows)}")
    cells = [re.sub(r"\s+", " ", td.get_text(" ", strip=True)) for td in rows[0].find_all("td")]
    if len(cells) != 6:
        raise ValueError(f"Unexpected official calendar columns: {cells}")
    expected = [
        "126회", "2026-10-13 [화] ~ 2026-10-22 [목]",
        "2026-10-13 [화] ~ 2026-10-22 [목]",
        "2026-11-21 [토]", "2026-12-17 [목]", "사범~8급",
    ]
    if cells != expected:
        raise ValueError(f"Official calendar row changed: {cells}")
    return cells


def build_events() -> list[dict]:
    cells = official_row()
    event = empty_event(
        f"{SOURCE_ID}:1", SOURCE_ID, 1, NAME,
        {"official_row": cells, "official_sha256": RAW_SHA256,
         "exam_already_held": True, "future_milestone": "result_2026-12-17"},
    )
    event.update(
        source_record_id="hanja114-2026-126",
        source_record_url=SOURCE_URL,
        qualification_id=QID,
        qualification_type="등록민간자격",
        exam_title="2026년 제126회 한자실력급수 자격시험",
        exam_kind="정기시험",
        round_label="제126회",
        phase="written",
        phase_raw="필기시험",
        schedule_year="2026",
        schedule_year_basis="official_issuer_calendar",
        registration_start="2026-10-13",
        registration_end="2026-10-22",
        online_registration_raw=cells[1],
        online_registration_start="2026-10-13",
        online_registration_end="2026-10-22",
        in_person_registration_raw=cells[2],
        in_person_registration_start="2026-10-13",
        in_person_registration_end="2026-10-22",
        exam_date_raw=cells[3],
        exam_start="2026-11-21",
        exam_end="2026-11-21",
        exam_start_time="15:00",
        result_date="2026-12-17",
    )
    return [event]


def verify_catalog(connection: sqlite3.Connection, events: list[dict]) -> None:
    identity = connection.execute(
        "SELECT family,name,managing_body FROM qualification WHERE id=?", (QID,),
    ).fetchone()
    if identity != ("private", NAME, BODY):
        raise ValueError(f"Hanji qualification identity changed: {identity}")
    for event in events:
        duplicate = connection.execute(
            """SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=?
               AND round_label=? AND source_id<>?""",
            (QID, event["exam_start"], event["round_label"], SOURCE_ID),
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
            "title": "2026년 제126회 한자실력급수 자격시험 일정",
            "provider": BODY,
            "source_url": SOURCE_URL,
            "raw_path": str(RAW_PATH.relative_to(ROOT)).replace("\\", "/"),
            "retrieved_at_kst": datetime.fromtimestamp(RAW_PATH.stat().st_mtime, KST).isoformat(timespec="seconds"),
            "source_modified_at": None,
            "sha256": RAW_SHA256,
            "rows": len(events),
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, events)
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("Foreign-key violation after hanja calendar import")
        after = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
        if after != before - old + len(events):
            raise ValueError("Unexpected event count after hanja calendar import")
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
        "official_archive": {"path": str(RAW_PATH.relative_to(ROOT)).replace("\\", "/"), "sha256": RAW_SHA256},
        "events": [{key: event[key] for key in (
            "id", "phase", "registration_start", "registration_end",
            "exam_start", "exam_end", "result_date", "source_record_url",
        )} for event in events],
        "import_applied": args.do_import,
        "import_outcome": outcome,
        "note": "시험은 2026-11-21 종료, 합격자 발표는 2026-12-17 예정. 공식 페이지에 2027 시험일은 아직 없습니다.",
    }
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"events": len(events), "import_applied": args.do_import, "outcome": outcome}, ensure_ascii=False))


if __name__ == "__main__":
    main()
