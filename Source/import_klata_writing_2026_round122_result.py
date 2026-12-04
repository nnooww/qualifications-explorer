"""Import the official 122nd 한국실용글쓰기검정 result on 2026-12-22.

The 2026-11-21 exam is over, but score publication is still scheduled.
Validation checks issuer notices and the PQI acquisition threshold. The
catalog is changed only with --import.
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
AUDIT = ROOT / "audit_klata_writing_2026_round122_result.json"
KST = timezone(timedelta(hours=9))
QID = "P:2008-0123"
NAME = "한국실용글쓰기검정"
BODY = "(사)한국국어능력평가협회"
SOURCE_ID = "klata-writing-2026-round122-result"
SOURCES = {
    "result": {
        "url": "https://www.klata.or.kr/board/view?board_article_id=12601",
        "raw": "raw/klata_writing_2026_round122_result_20261205.html",
        "sha256": "d95c8e580fcb2f9087aab93ff22c38565e40740c8f4298514dd50242a0842813",
    },
    "exam": {
        "url": "https://www.klata.or.kr/board/view?board_article_id=12594",
        "raw": "raw/klata_writing_2026_round122_exam_20261205.html",
        "sha256": "6394eb206a220b551d39c6cab41abf486950c0621e78096703fb069bd324a327",
    },
    "pqi": {
        "url": "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=224",
        "raw": "raw/pqi_klata_writing_20261205.html",
        "sha256": "5d2bd9041f4a540c6f1851b92833f9ffabd2dcf0eb296bdeb92aeb5c7f3a6a73",
    },
}


def checked_soup(label: str) -> BeautifulSoup:
    source = SOURCES[label]
    raw = (ROOT / source["raw"]).read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != source["sha256"]:
        raise ValueError(f"Official {label} archive SHA-256 changed: {digest}")
    return BeautifulSoup(raw, "html.parser")


def validate_sources() -> dict:
    result = re.sub(r"\s+", " ", checked_soup("result").get_text(" ", strip=True))
    exam = re.sub(r"\s+", " ", checked_soup("exam").get_text(" ", strip=True))
    pqi = checked_soup("pqi")
    if "제122회 한국실용글쓰기검정 성적 발표 일정 안내" not in result:
        raise ValueError("Wrong official result notice")
    if not re.search(r"2026년 11월 21일\(토\) 시행된.*?122회 한국실용글쓰기검정", result):
        raise ValueError("Official result notice exam date changed")
    if not re.search(r"122회 한국실용글쓰기 검정 성적 발표일\s*:\s*2026년 12월 22일\(화\)", result):
        raise ValueError("Official result date changed")
    if "제122회 2026년 11월 21일(토) 일정 및 시험안내" not in exam:
        raise ValueError("Wrong official exam notice")
    if not re.search(r"\[접수기간\]\s*2026년 10월 19일\(월\)\s*~\s*2026년 11월 9일\(월\)", exam):
        raise ValueError("Official registration dates changed")
    pqi_text = re.sub(r"\s+", " ", pqi.get_text(" ", strip=True))
    if "한국실용글쓰기검정" not in pqi_text or "2008-0123" not in pqi_text or BODY not in pqi_text:
        raise ValueError("PQI qualification identity changed")
    rows = [[cell.get_text(" ", strip=True) for cell in tr.find_all(["td", "th"])]
            for tr in pqi.find_all("tr")]
    acquired_2024 = sum(int(row[5].replace(",", "")) for row in rows
                        if len(row) >= 7 and row[0] == "2024" and row[5].replace(",", "").isdigit())
    if acquired_2024 < 1000:
        raise ValueError(f"Official PQI annual acquisitions below threshold: {acquired_2024}")
    return {"pqi_2024_acquisitions": acquired_2024}


def build_events() -> list[dict]:
    evidence = validate_sources()
    event = empty_event(
        f"{SOURCE_ID}:122", SOURCE_ID, 1, NAME,
        {"official_notice_sha256": {key: source["sha256"] for key, source in SOURCES.items()},
         "exam_already_held": True, "future_milestone": "score_2026-12-22",
         "scores_available_after_midnight": True,
         "pqi_2024_acquisitions": evidence["pqi_2024_acquisitions"]},
    )
    event.update(
        source_record_id="KLATA-2026-122",
        source_record_url=SOURCES["result"]["url"],
        qualification_id=QID,
        qualification_type="민간자격",
        exam_title="2026년 제122회 한국실용글쓰기검정",
        exam_kind="정기시험",
        round_label="제122회",
        phase="written",
        phase_raw="필기시험",
        schedule_year="2026",
        schedule_year_basis="official_issuer_notice",
        registration_start="2026-10-19",
        registration_end="2026-11-09",
        online_registration_raw="2026년 10월 19일(월) ~ 2026년 11월 9일(월)",
        online_registration_start="2026-10-19",
        online_registration_end="2026-11-09",
        exam_date_raw="2026년 11월 21일(토)",
        exam_start="2026-11-21",
        exam_end="2026-11-21",
        result_date="2026-12-22",
    )
    return [event]


def verify_catalog(connection: sqlite3.Connection, events: list[dict]) -> None:
    identity = connection.execute(
        "SELECT family,name,managing_body,registration_number FROM qualification WHERE id=?", (QID,),
    ).fetchone()
    if identity != ("private", NAME, BODY, "2008-0123"):
        raise ValueError(f"KLATA qualification identity changed: {identity}")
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
    source = SOURCES["result"]
    raw_path = ROOT / source["raw"]
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "제122회 한국실용글쓰기검정 성적 발표 일정 안내",
            "provider": BODY,
            "source_url": source["url"],
            "raw_path": source["raw"],
            "retrieved_at_kst": datetime.fromtimestamp(raw_path.stat().st_mtime, KST).isoformat(timespec="seconds"),
            "source_modified_at": "2026-11-23",
            "sha256": source["sha256"],
            "rows": len(events),
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, events)
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("Foreign-key violation after KLATA import")
        after = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
        if after != before - old + len(events):
            raise ValueError("Unexpected KLATA event count")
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
        "registration_number": "2008-0123",
        "managing_body": BODY,
        "pqi_2024_acquisitions": validate_sources()["pqi_2024_acquisitions"],
        "official_sources": SOURCES,
        "events": [{key: event[key] for key in (
            "id", "phase", "registration_start", "registration_end",
            "exam_start", "exam_end", "result_date", "source_record_url",
        )} for event in events],
        "existing_2027_rounds_not_modified": "제123회~제129회",
        "import_applied": args.do_import,
        "import_outcome": outcome,
    }
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"events": len(events), "import_applied": args.do_import, "outcome": outcome}, ensure_ascii=False))


if __name__ == "__main__":
    main()
