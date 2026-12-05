"""Import two 2027 HUFS FLEX listening/reading rounds for six PQI IDs.

By default verifies frozen primary sources and the selected catalog read-only.
Pass --import to write a selected database. No German/speaking/writing events.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sqlite3

import bs4

from audit_hufs_flex_2027_six_agent import (
    AUDIT_PATH, DEFERRED, ISSUER, NOTICE_URL, QUALIFICATIONS, ROOT, parse_rounds,
)
from audit_private_fourth10_20261205_agent import row_value
from build_exam_events import INSERT_EVENT, empty_event, upsert_source


SOURCE_ID = "hufs-flex-2027-six-listening-reading-20261206"


def verified_text(source: dict) -> str:
    body = (ROOT / source["raw_path"]).read_bytes()
    if len(body) != source["bytes"] or hashlib.sha256(body).hexdigest() != source["sha256"]:
        raise ValueError(f"Frozen source changed: {source['raw_path']}")
    return body.decode(source["encoding"], errors="replace")


def checked_audit() -> tuple[dict, list[dict]]:
    audit = json.loads(AUDIT_PATH.read_text("utf-8"))
    if audit["official_notice"]["url"] != NOTICE_URL or audit["eligible_future_events"] != 12:
        raise ValueError("Wrong official HUFS notice or event count")
    rounds = parse_rounds(verified_text(audit["official_notice"]))
    if rounds != audit["rounds"]:
        raise ValueError("Frozen notice differs from audited Korean calendar")
    checked = audit["eligible_listening_reading"]
    if len(checked) != 6 or {x["qualification_id"] for x in checked} != set(QUALIFICATIONS):
        raise ValueError("Expected exactly six eligible listening/reading credentials")
    for row in checked:
        qid = row["qualification_id"]
        name, detail_id, language = QUALIFICATIONS[qid]
        source = row["pqi_source"]
        if source["url"] != f"https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId={detail_id}":
            raise ValueError(f"Wrong PQI ID for {qid}")
        soup = bs4.BeautifulSoup(verified_text(source), "html.parser")
        if row_value(soup, "등록번호") != qid[2:] or ISSUER not in row_value(soup, "자격발급기관"):
            raise ValueError(f"PQI registration or issuer mismatch for {qid}")
        if row["name"] != name or row["language"] != language:
            raise ValueError(f"PQI language mismatch for {qid}")
        proof = row["prior_single_grade_annual_over_1000"]
        if proof is None or proof["year"] >= 2025 or proof["acquisitions"] <= 1000:
            raise ValueError(f"No verified cumulative threshold for {qid}")
        matched = False
        for tr in soup.select("#grdStatTb tbody tr"):
            cells = [c.get_text(" ", strip=True) for c in tr.find_all("td", recursive=False)]
            if len(cells) == 7 and cells[0] == str(proof["year"]) and cells[1] == proof["grade"]:
                matched = int(cells[5].replace(",", "")) == proof["acquisitions"]
        if not matched:
            raise ValueError(f"PQI acquisition proof changed for {qid}")
    german = audit["deferred_german_listening_reading"]
    if german["qualification_id"] not in DEFERRED or german["prior_single_grade_annual_over_1000"] is not None:
        raise ValueError("German deferral evidence changed")
    verified_text(german["pqi_source"])
    return audit, rounds


def make_events(rounds: list[dict]) -> list[dict]:
    events = []
    for qid, (name, _, language) in QUALIFICATIONS.items():
        for round_row in rounds:
            number = round_row["round"]
            record_id = f"{qid[2:]}:round{number}"
            event = empty_event(
                f"{SOURCE_ID}:{record_id}", SOURCE_ID, number,
                name, {"official_korean_row": round_row["official_row"],
                       "language": language, "registration_number": qid[2:]},
            )
            event.update(
                source_record_id=record_id,
                source_record_url=NOTICE_URL,
                qualification_id=qid,
                qualification_type="국가공인민간자격",
                exam_title=f"{name} 2027년 제{number}회 정기시험",
                exam_kind="FLEX 정기시험",
                round_label=f"제{number}회",
                phase="unspecified",
                phase_raw="듣기/읽기",
                schedule_year="2027",
                schedule_year_basis="official_full_date",
                registration_start=round_row["registration_start"],
                registration_end=round_row["registration_end"],
                exam_date_raw=round_row["official_row"][2],
                exam_start=round_row["exam_date"],
                exam_end=round_row["exam_date"],
                result_date=round_row["result_date"],
            )
            events.append(event)
    if len(events) != 12 or len({e["id"] for e in events}) != 12:
        raise ValueError("Expected twelve unique FLEX events")
    return events


def verify_catalog(connection: sqlite3.Connection) -> None:
    for qid, (name, _, _) in QUALIFICATIONS.items():
        row = connection.execute(
            "SELECT name,managing_body,status,registration_number,accredited "
            "FROM qualification WHERE id=?", (qid,)
        ).fetchone()
        if row != (name, ISSUER, "등록완료", qid[2:], "공인"):
            raise ValueError(f"Catalog identity mismatch for {qid}: {row}")


def import_events(connection: sqlite3.Connection, audit: dict, events: list[dict]) -> None:
    connection.execute("PRAGMA foreign_keys=ON")
    current = connection.execute(
        "SELECT qualification_id,exam_start,round_label FROM exam_event "
        "WHERE qualification_id IN (" + ",".join("?" * len(QUALIFICATIONS)) + ") "
        "AND source_id<>?",
        (*QUALIFICATIONS.keys(), SOURCE_ID),
    ).fetchall()
    existing_keys = set(current)
    if any((e["qualification_id"], e["exam_start"], e["round_label"]) in existing_keys for e in events):
        raise ValueError("FLEX round already exists from another source")
    source = audit["official_notice"]
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "한국외국어대학교 2027년 FLEX 정기시험 듣기/읽기 일정",
            "provider": ISSUER,
            "source_url": NOTICE_URL,
            "raw_path": source["raw_path"],
            "retrieved_at_kst": audit["checked_at_kst"],
            "source_modified_at": "2026-11-30",
            "sha256": source["sha256"],
            "rows": 2,
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, events)
    saved = connection.execute("SELECT count(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,)).fetchone()[0]
    if saved != 12:
        raise ValueError(f"Expected 12 saved FLEX events, got {saved}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=pathlib.Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    audit, rounds = checked_audit()
    events = make_events(rounds)
    if args.do_import:
        with sqlite3.connect(args.database, timeout=30) as connection:
            verify_catalog(connection)
            import_events(connection, audit, events)
    else:
        with sqlite3.connect(f"file:{args.database.resolve()}?mode=ro", uri=True) as connection:
            verify_catalog(connection)
    print(json.dumps({
        "imported": args.do_import,
        "qualifications": len(QUALIFICATIONS),
        "events": len(events),
        "exam_dates": sorted({e["exam_start"] for e in events}),
        "result_dates": sorted({e["result_date"] for e in events}),
        "german_deferred": True,
    }, ensure_ascii=True))


if __name__ == "__main__":
    main()
