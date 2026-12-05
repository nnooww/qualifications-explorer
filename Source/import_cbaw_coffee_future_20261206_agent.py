"""Import 22 published CBAW coffee-barista sittings from frozen issuer pages.

Default is a read-only verification. Pass --import to write the selected DB.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sqlite3

import bs4

from audit_cbaw_coffee_future_20261206_agent import (
    AS_OF, AUDIT_PATH, ISSUER, QID, REG, ROOT, norm, parse_coffee,
    table_rows, unique_sessions,
)
from audit_private_fourth10_20261205_agent import row_value
from build_exam_events import INSERT_EVENT, empty_event, upsert_source


SOURCE_PREFIX = "cbaw-coffee-future-20261206"
PAGES_WITH_EVENTS = (1, 2, 3, 5)


def verified_text(source: dict) -> str:
    path = ROOT / source["raw_path"]
    body = path.read_bytes()
    actual = hashlib.sha256(body).hexdigest()
    if actual != source["sha256"] or len(body) != source["bytes"]:
        raise ValueError(f"Frozen source changed: {path}")
    return body.decode(source.get("body_encoding", "utf-8"), errors="replace")


def event_key(session: dict) -> str:
    value = "|".join((session["exam_date"], session["exam_time"],
                      session["venue"], session["grade"], session["phase"]))
    return hashlib.sha1(value.encode("utf-8")).hexdigest()[:20]


def checked_sessions() -> tuple[dict, list[dict]]:
    audit = json.loads(AUDIT_PATH.read_text(encoding="utf-8"))
    if audit["qualification_id"] != QID or audit["registration_number"] != REG:
        raise ValueError("Wrong qualification in CBAW audit")
    if audit["issuer"] != ISSUER or audit["as_of_kst_date"] != AS_OF:
        raise ValueError("Wrong issuer or frozen cutoff in CBAW audit")
    if audit["acquisitions_2025_total"] != 1007 or audit["lifetime_acquisitions_lower_bound"] <= 1000:
        raise ValueError("Acquisition threshold is not verified")
    pqi = bs4.BeautifulSoup(verified_text(audit["pqi_source"]), "html.parser")
    if row_value(pqi, "등록번호") != REG or ISSUER not in row_value(pqi, "자격발급기관"):
        raise ValueError("PQI registration or issuer changed in frozen source")
    if row_value(pqi, "홈페이지") != "www.cbaw.co.kr":
        raise ValueError("PQI issuer homepage mismatch")
    profile = verified_text(audit["issuer_profile_source"])
    if REG not in profile or ISSUER not in profile:
        raise ValueError("Issuer qualification profile mismatch")
    raw_rows = []
    for page, source in enumerate(audit["official_calendar_pages"], 1):
        if source["url"] != f"https://www.cbaw.co.kr/page/sub2_list.php?page={page}":
            raise ValueError(f"Unexpected official page {page}")
        rows = table_rows(verified_text(source))
        if len(rows) != source["published_rows"] or len(rows) != 10:
            raise ValueError(f"Official page row count changed: {page}")
        for ordinal, row in enumerate(rows, 1):
            item = parse_coffee(row)
            if item:
                raw_rows.append({"page": page, "row": ordinal, **item})
    sessions = unique_sessions(raw_rows)
    if len(raw_rows) != 22 or len(sessions) != 22:
        raise ValueError(f"Expected 22 separate coffee sittings, got {len(raw_rows)} rows and {len(sessions)} sessions")
    if sessions != audit["sessions"]:
        raise ValueError("Frozen official rows differ from the human-audited sessions")
    if {s["canonical_page"] for s in sessions} != set(PAGES_WITH_EVENTS):
        raise ValueError("Unexpected CBAW source page set")
    if not any(s["exam_date"] == "2027-01-05" for s in sessions):
        raise ValueError("Official 2027-01-05 row is missing")
    return audit, sessions


def make_events(sessions: list[dict]) -> list[dict]:
    events = []
    for session in sessions:
        page = session["canonical_page"]
        row = session["canonical_row"]
        source_id = f"{SOURCE_PREFIX}-p{page:02}"
        record_id = f"p{page:02}:r{row:02}"
        payload = {
            "official_row": session["official_rows"][0],
            "source_page": page,
            "source_row": row,
            "grade": session["grade"],
            "issuer_registration_number": REG,
        }
        event = empty_event(f"{source_id}:{event_key(session)}", source_id,
                            row, "커피바리스타", payload)
        kind = "필기검정" if session["phase"] == "written" else "실기검정"
        event.update(
            source_record_id=record_id,
            source_record_url=f"https://www.cbaw.co.kr/page/sub2_list.php?page={page}",
            qualification_id=QID,
            qualification_type="등록민간자격",
            exam_title=f"커피바리스타 {session['grade']} {kind} ({session['venue']})",
            exam_kind="시험장별 검정",
            round_label=session["grade"],
            phase=session["phase"],
            phase_raw="필기" if session["phase"] == "written" else "실기",
            schedule_year=session["exam_date"][:4],
            schedule_year_basis="official_full_date",
            registration_start=session["registration_start"],
            registration_end=session["registration_end"],
            exam_date_raw=session["official_rows"][0]["exam_at"],
            exam_start=session["exam_date"],
            exam_end=session["exam_date"],
            exam_start_time=session["exam_time"],
            exam_location=session["venue"],
        )
        events.append(event)
    if len({e["id"] for e in events}) != 22:
        raise ValueError("Event IDs are not unique")
    return events


def verify_catalog(connection: sqlite3.Connection) -> None:
    q = connection.execute(
        "SELECT name,managing_body,status,registration_number FROM qualification WHERE id=?", (QID,)
    ).fetchone()
    if q != ("커피바리스타", ISSUER, "등록완료", REG):
        raise ValueError(f"Catalog identity mismatch: {q}")


def import_events(connection: sqlite3.Connection, audit: dict, events: list[dict]) -> None:
    connection.execute("PRAGMA foreign_keys=ON")
    source_ids = [f"{SOURCE_PREFIX}-p{page:02}" for page in PAGES_WITH_EVENTS]
    prior = connection.execute(
        "SELECT source_id,exam_start,exam_start_time,exam_location,phase,round_label "
        "FROM exam_event WHERE qualification_id=? AND exam_start>=?",
        (QID, AS_OF),
    ).fetchall()
    old_other = {(r[1], r[2], r[3], r[4], r[5]) for r in prior if r[0] not in source_ids}
    new_keys = {(e["exam_start"], e["exam_start_time"], e["exam_location"],
                 e["phase"], e["round_label"]) for e in events}
    if old_other & new_keys:
        raise ValueError("Existing source already stores one of these CBAW sittings")
    with connection:
        for page in PAGES_WITH_EVENTS:
            source = audit["official_calendar_pages"][page - 1]
            upsert_source(connection, {
                "id": f"{SOURCE_PREFIX}-p{page:02}",
                "title": f"월드커피바리스타협회 커피바리스타 시험장별 검정 목록 {page}페이지 (2026-12-06 확인)",
                "provider": ISSUER,
                "source_url": source["url"],
                "raw_path": source["raw_path"],
                "retrieved_at_kst": audit["checked_at_kst"],
                "source_modified_at": None,
                "sha256": source["sha256"],
                "rows": source["published_rows"],
            })
        for source_id in source_ids:
            connection.execute("DELETE FROM exam_event WHERE source_id=?", (source_id,))
        connection.executemany(INSERT_EVENT, events)
    count = connection.execute(
        f"SELECT count(*) FROM exam_event WHERE source_id IN ({','.join('?' * len(source_ids))})",
        source_ids,
    ).fetchone()[0]
    if count != 22:
        raise ValueError(f"Expected 22 saved CBAW events, got {count}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=pathlib.Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    audit, sessions = checked_sessions()
    events = make_events(sessions)
    if args.do_import:
        with sqlite3.connect(args.database, timeout=30) as connection:
            verify_catalog(connection)
            import_events(connection, audit, events)
    else:
        with sqlite3.connect(f"file:{args.database.resolve()}?mode=ro", uri=True) as connection:
            verify_catalog(connection)
    print(json.dumps({
        "imported": args.do_import,
        "qualification_id": QID,
        "events": len(events),
        "written": sum(e["phase"] == "written" for e in events),
        "practical": sum(e["phase"] == "practical" for e in events),
        "first_date": min(e["exam_start"] for e in events),
        "last_date": max(e["exam_start"] for e in events),
    }, ensure_ascii=True))


if __name__ == "__main__":
    main()
