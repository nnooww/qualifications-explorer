"""Import 2026 한국어문회 regular 115 and occasional 20 result dates.

Both examinations were held on 2026-11-21 and are distinct from the already
stored occasional rounds 21 and 22 on 2026-12-19. Run without flags to
validate official archived calendars; pass --import to update a catalog.
"""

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
DATABASE = ROOT / "catalog.sqlite3"
AUDIT = ROOT / "audit_eomun_hanja_2026_nov_results.json"
KST = timezone(timedelta(hours=9))
QID = "P:2008-0645"
NAME = "한자능력급수"
BODY = "(사)한국어문회"
SOURCES = {
    "regular": {
        "source_id": "eomun-hanja-2026-regular115-result",
        "url": "https://www.hanja.re.kr/kccpt/apply/raMainExam.do",
        "raw": "raw/eomun_hanja_regular_schedule_20261205.html",
        "sha256": "b711f4593fea51fb03fd8792bfb844bcd431b462478704ff79c1d3ba2d0a4dbf",
        "row": ["115회", "2026.10.19 ~ 2026.10.23", "2026.11.21", "11:00", "15:00", "2026.12.18"],
    },
    "occasional": {
        "source_id": "eomun-hanja-2026-occasional20-result",
        "url": "https://www.hanja.re.kr/kccpt/apply/eaEveryExam.do",
        "raw": "raw/eomun_hanja_occasional_schedule_20261205.html",
        "sha256": "d3e43358a2c91b590d441f13b895af2a32f8276515645a9149a901c4949cac38",
        "row": ["2026년", "제20회", "2026-10-21(Wed)~2026-10-23(Fri)",
                "2026-11-21(Sat)", "15:00", "2026-12-18(Fri)",
                "4급·4급II·5급·5급II·6급·6급II·7급·7급II·8급"],
    },
}


def validated_rows() -> dict[str, list[str]]:
    rows = {}
    for label, source in SOURCES.items():
        raw = (ROOT / source["raw"]).read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if digest != source["sha256"]:
            raise ValueError(f"Official 한국어문회 archive SHA-256 changed: {label}: {digest}")
        soup = BeautifulSoup(raw, "html.parser")
        round_marker = "115회" if label == "regular" else "제20회"
        matching = [
            [cell.get_text(" ", strip=True) for cell in tr.find_all(["td", "th"])]
            for tr in soup.find_all("tr")
            if round_marker in tr.get_text(" ", strip=True)
        ]
        if matching != [source["row"]]:
            raise ValueError(f"Official 한국어문회 {label} calendar row changed: {matching}")
        rows[label] = matching[0]
    return rows


def build_events() -> list[dict]:
    rows = validated_rows()
    events = []
    for index, label in enumerate(("regular", "occasional"), 1):
        source = SOURCES[label]
        regular = label == "regular"
        round_label = "제115회 정기" if regular else "제20회 수시"
        event = empty_event(
            f"{source['source_id']}:1", source["source_id"], 1, NAME,
            {"official_row": rows[label], "official_page_sha256": source["sha256"],
             "exam_already_held": True, "future_milestone": "result_2026-12-18",
             "grade_scope": "전 급수; 4~8급 11:00, 특급~3급II 15:00" if regular
             else "4급~8급 및 II 등급; 15:00"},
        )
        event.update(
            source_record_id=f"KCCPT-2026-{'REG115' if regular else 'OCC20'}",
            source_record_url=source["url"],
            qualification_id=QID,
            qualification_type="민간자격",
            exam_title=f"2026년 {round_label} 전국한자능력검정시험",
            exam_kind="정기시험" if regular else "수시시험",
            round_label=round_label,
            phase="written",
            phase_raw="필기시험",
            schedule_year="2026",
            schedule_year_basis="official_issuer_calendar",
            registration_start="2026-10-19" if regular else "2026-10-21",
            registration_end="2026-10-23",
            online_registration_raw=source["row"][1 if regular else 2],
            online_registration_start="2026-10-19" if regular else "2026-10-21",
            online_registration_end="2026-10-23",
            exam_date_raw=source["row"][2 if regular else 3],
            exam_start="2026-11-21",
            exam_end="2026-11-21",
            exam_start_time=None if regular else "15:00",
            result_date="2026-12-18",
        )
        events.append(event)
    return events


def verify_catalog(connection: sqlite3.Connection, events: list[dict]) -> None:
    identity = connection.execute(
        "SELECT family,name,managing_body FROM qualification WHERE id=?", (QID,),
    ).fetchone()
    if identity != ("private", NAME, BODY):
        raise ValueError(f"한국어문회 qualification identity changed: {identity}")
    for event in events:
        duplicate = connection.execute(
            """SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=?
               AND round_label=? AND source_id<>?""",
            (QID, event["exam_start"], event["round_label"], event["source_id"]),
        ).fetchone()
        if duplicate:
            raise ValueError(f"Exam already recorded by another source: {duplicate[0]}")


def import_events(connection: sqlite3.Connection, events: list[dict]) -> dict:
    verify_catalog(connection, events)
    before = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
    source_ids = tuple(source["source_id"] for source in SOURCES.values())
    old = connection.execute(
        f"SELECT COUNT(*) FROM exam_event WHERE source_id IN ({','.join('?' for _ in source_ids)})",
        source_ids,
    ).fetchone()[0]
    with connection:
        for source in SOURCES.values():
            raw_path = ROOT / source["raw"]
            upsert_source(connection, {
                "id": source["source_id"],
                "title": "2026년 한국어문회 정기·수시 시험 일정",
                "provider": BODY,
                "source_url": source["url"],
                "raw_path": source["raw"],
                "retrieved_at_kst": datetime.fromtimestamp(raw_path.stat().st_mtime, KST).isoformat(timespec="seconds"),
                "source_modified_at": None,
                "sha256": source["sha256"],
                "rows": 1,
            })
            connection.execute("DELETE FROM exam_event WHERE source_id=?", (source["source_id"],))
        connection.executemany(INSERT_EVENT, events)
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("Foreign-key violation after 한국어문회 import")
        after = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
        if after != before - old + len(events):
            raise ValueError("Unexpected 한국어문회 event count")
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
        "annual_acquisitions_2025": 41646,
        "official_sources": SOURCES,
        "events": [{key: event[key] for key in (
            "id", "exam_title", "registration_start", "registration_end",
            "exam_start", "exam_start_time", "result_date", "source_record_url",
        )} for event in events],
        "existing_rounds_not_modified": ["제21회 수시", "제22회 수시"],
        "import_applied": args.do_import,
        "import_outcome": outcome,
    }
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"events": len(events), "import_applied": args.do_import, "outcome": outcome}, ensure_ascii=False))


if __name__ == "__main__":
    main()
