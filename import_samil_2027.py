"""Import Samil Accounting Corporation's published 2027 examination notice.

The public exam-plan JSON has no 2027 rows yet. These dates were transcribed
from the issuer's 2026-10-28 notice image, retained and pinned by SHA-256.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
NOTICE_IMAGE = ROOT / "raw" / "samil_2027_notice.png"
AUDIT = ROOT / "audit_samil_2027.json"
SOURCE_ID = "samil-2027-announcement"
SOURCE_URL = "https://www.samilexam.com/notice/945"
EXPECTED_SHA256 = "6aaa01c3bacabb9707af808a8c613a2b95c14fc7574812f412a958a751a7d907"
ISSUER = "삼일회계법인"

# Official notice: registration start/end, exam day, result day, by round.
ROUNDS = (
    (1, "01-05", "01-12", "01-30", "02-05"),
    (2, "02-25", "03-04", "03-27", "04-02"),
    (3, "04-22", "04-29", "05-22", "05-28"),
    (4, "06-01", "06-08", "06-26", "07-02"),
    (5, "07-06", "07-13", "07-31", "08-06"),
    (6, "08-26", "09-02", "09-25", "10-01"),
    (7, "10-14", "10-21", "11-13", "11-19"),
    (8, "11-23", "11-30", "12-18", "12-24"),
)
QUALIFICATIONS = (
    ("P:2008-0106", "재경관리사", None, "공인민간자격", tuple(range(1, 9))),
    ("P:2008-0105", "회계관리", "1급", "공인민간자격", tuple(range(1, 9))),
    ("P:2008-0105", "회계관리", "2급", "공인민간자격", tuple(range(1, 9))),
    ("P:2011-0955", "국제회계전문가", None, "등록민간자격", (3, 7)),
    ("P:2011-0954", "공공회계전문가", None, "등록민간자격", (3, 7)),
)


def official_rows() -> list[dict]:
    digest = hashlib.sha256(NOTICE_IMAGE.read_bytes()).hexdigest()
    if digest != EXPECTED_SHA256:
        raise ValueError("Samil official notice image changed; recheck the transcribed dates")
    if [row[0] for row in ROUNDS] != list(range(1, 9)):
        raise ValueError("Samil notice must have eight consecutive regular rounds")
    result = []
    for number, *short_dates in ROUNDS:
        dates = [date.fromisoformat(f"2027-{value}") for value in short_dates]
        if not (dates[0] < dates[1] < dates[2] < dates[3]):
            raise ValueError(f"Samil round {number} date order is invalid")
        if dates[2].weekday() != 5 or dates[3].weekday() != 4:
            raise ValueError(f"Samil round {number} weekdays differ from notice")
        result.append({
            "round": number,
            "registration_start": dates[0].isoformat(),
            "registration_end": dates[1].isoformat(),
            "exam_date": dates[2].isoformat(),
            "result_date": dates[3].isoformat(),
        })
    return result


def catalog_identities(connection: sqlite3.Connection) -> dict[str, dict]:
    connection.row_factory = sqlite3.Row
    identities = {}
    for identifier, name, _grade, qualification_type, _rounds in QUALIFICATIONS:
        if identifier in identities:
            continue
        row = connection.execute(
            "SELECT id,name,family,managing_body,status,registration_number,accredited "
            "FROM qualification WHERE id=?", (identifier,),
        ).fetchone()
        if row is None:
            raise ValueError(f"Missing PQI registration: {identifier}")
        identity = dict(row)
        expected_accreditation = "공인" if qualification_type == "공인민간자격" else "등록"
        if (identity["name"] != name or identity["family"] != "private"
                or identity["managing_body"] != ISSUER or identity["status"] != "등록완료"
                or identity["registration_number"] != identifier[2:]
                or identity["accredited"] != expected_accreditation):
            raise ValueError(f"PQI identity changed: {identity}")
        identities[identifier] = identity
    return identities


def build_events(rows: list[dict], identities: dict[str, dict]) -> list[dict]:
    by_round = {row["round"]: row for row in rows}
    events = []
    for identifier, name, grade, qualification_type, rounds in QUALIFICATIONS:
        for number in rounds:
            row = by_round[number]
            label = f"{name}{grade or ''}"
            displayed_round = (1 if number == 3 else 2) if identifier in {
                "P:2011-0955", "P:2011-0954"
            } else number
            source_row = len(events) + 1
            event = empty_event(
                f"{SOURCE_ID}:{identifier}:{grade or 'all'}:{number}",
                SOURCE_ID, source_row, name,
                {"grade": grade, "round": number, **row},
            )
            event.update(
                source_record_id=f"{identifier}:{grade or 'all'}:{number}",
                source_record_url=SOURCE_URL,
                qualification_id=identifier,
                qualification_type=qualification_type,
                exam_title=f"2027년 {label} 제{displayed_round}회 시험",
                exam_kind="정기시험",
                round_label=f"제{displayed_round}회" + (f" {grade}" if grade else ""),
                phase="unspecified",
                phase_raw="시험",
                schedule_year="2027",
                schedule_year_basis="official_issuer_announcement",
                registration_start=row["registration_start"],
                registration_end=row["registration_end"],
                online_registration_raw=(
                    f"{row['registration_start']}~{row['registration_end']}"
                ),
                online_registration_start=row["registration_start"],
                online_registration_end=row["registration_end"],
                exam_date_raw=row["exam_date"],
                exam_start=row["exam_date"],
                exam_end=row["exam_date"],
                result_date=row["result_date"],
            )
            events.append(event)
    if len(events) != 28 or len(identities) != 4:
        raise ValueError("Samil qualification or event count changed")
    return events


def import_events(connection: sqlite3.Connection, events: list[dict]) -> None:
    source = {
        "id": SOURCE_ID,
        "title": "2027년 삼일회계법인 자격시험 시행일정 안내",
        "provider": ISSUER,
        "source_url": SOURCE_URL,
        "raw_path": str(NOTICE_IMAGE.relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "source_modified_at": "2026-10-28",
        "sha256": EXPECTED_SHA256,
        "rows": len(events),
    }
    connection.execute("PRAGMA foreign_keys = ON")
    with connection:
        upsert_source(connection, source)
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, events)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    rows = official_rows()
    with sqlite3.connect(args.database, timeout=30) as connection:
        identities = catalog_identities(connection)
        events = build_events(rows, identities)
        if args.do_import:
            import_events(connection, events)
    args.audit_output.write_text(json.dumps({
        "source_url": SOURCE_URL, "source_sha256": EXPECTED_SHA256,
        "qualification_ids": list(identities), "event_count": len(events),
        "rows": rows,
        "specialist_rounds": [3, 7],
        "note": "Official notice says 2027 tax revisions apply from round 3.",
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events),
                      "qualifications": len(identities)}))


if __name__ == "__main__":
    main()
