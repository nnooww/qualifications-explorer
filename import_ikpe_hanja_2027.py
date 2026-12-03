"""Import the official 2027 Korean Hanja test date by delivery mode."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
HTML = ROOT / "raw" / "ikpe_hanja_2027_home.html"
AUDIT = ROOT / "audit_ikpe_hanja_2027.json"
SOURCE_ID = "ikpe-hanja-2027-94"
SOURCE_URL = "https://hanja.ikpe.or.kr/"
EXPECTED_SHA256 = "eba9cb1f805e5f4ef3a0f40d748951e5e2d9e17ff453f6ef7c13e00d12486d6c"
QUALIFICATION_ID = "P:2008-0496"


def official_rows() -> list[dict]:
    raw = HTML.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED_SHA256:
        raise ValueError("IKPE official homepage changed; recheck exam dates")
    page = BeautifulSoup(raw, "html.parser")
    rows = []
    for tr in page.find_all("tr"):
        cells = [cell.get_text(" ", strip=True)
                 for cell in tr.find_all(["th", "td"], recursive=False)]
        if len(cells) != 5 or cells[0] != "한국한자검정" or "제94회" not in cells[1]:
            continue
        mode = "CBT" if "CBT-고사장" in cells[1] else "IBT" if "IBT-비대면" in cells[1] else None
        if mode is None:
            raise ValueError(f"Unexpected IKPE delivery mode: {cells[1]!r}")
        if not re.fullmatch(r"26\.11\.23\s*~\s*26\.12\.28", cells[2]):
            raise ValueError(f"Unexpected IKPE registration period: {cells[2]!r}")
        if not re.fullmatch(r"27년\s*02월\s*20일\(토\)", cells[3]):
            raise ValueError(f"Unexpected IKPE exam day: {cells[3]!r}")
        if not re.fullmatch(r"2027년\s*03월\s*10일", cells[4]):
            raise ValueError(f"Unexpected IKPE result day: {cells[4]!r}")
        rows.append({
            "round": 94, "mode": mode,
            "registration_start": "2026-11-23", "registration_end": "2026-12-28",
            "exam_date": "2027-02-20", "result_date": "2027-03-10",
        })
    if sorted(row["mode"] for row in rows) != ["CBT", "IBT"]:
        raise ValueError("Expected one CBT and one IBT row for the 94th test")
    if date.fromisoformat(rows[0]["exam_date"]).weekday() != 5:
        raise ValueError("IKPE official Saturday date disagrees with calendar")
    return rows


def catalog_identity(connection: sqlite3.Connection) -> dict:
    connection.row_factory = sqlite3.Row
    row = connection.execute(
        "SELECT id,name,family,managing_body,status,registration_number,accredited "
        "FROM qualification WHERE id=?", (QUALIFICATION_ID,),
    ).fetchone()
    if row is None:
        raise ValueError("IKPE PQI registration missing")
    identity = dict(row)
    if identity != {
        "id": QUALIFICATION_ID, "name": "한국한자검정",
        "family": "private", "managing_body": "(사)한국평생교육평가원",
        "status": "등록완료", "registration_number": "2008-0496",
        "accredited": "부분공인",
    }:
        raise ValueError(f"IKPE PQI identity changed: {identity}")
    return identity


def build_events(rows: list[dict], identity: dict) -> list[dict]:
    events = []
    for index, row in enumerate(rows, start=1):
        mode = row["mode"]
        event = empty_event(
            f"{SOURCE_ID}:{mode}", SOURCE_ID, index, identity["name"], row,
        )
        event.update(
            source_record_id=f"94:{mode}", source_record_url=SOURCE_URL,
            qualification_id=QUALIFICATION_ID,
            qualification_type="등록민간자격",
            exam_title=f"제94회 한국한자검정 {mode}",
            exam_kind="고사장 CBT" if mode == "CBT" else "비대면 IBT",
            round_label=f"제94회 {mode}",
            phase="unspecified", phase_raw="검정",
            schedule_year="2027", schedule_year_basis="official_issuer_schedule",
            registration_start=row["registration_start"],
            registration_end=row["registration_end"],
            online_registration_raw=(
                f"{row['registration_start']}~{row['registration_end']}"
            ),
            online_registration_start=row["registration_start"],
            online_registration_end=row["registration_end"],
            exam_date_raw=row["exam_date"],
            exam_start=row["exam_date"], exam_end=row["exam_date"],
            exam_location="고사장" if mode == "CBT" else "비대면",
            result_date=row["result_date"],
        )
        events.append(event)
    return events


def import_events(connection: sqlite3.Connection, events: list[dict]) -> None:
    source = {
        "id": SOURCE_ID,
        "title": "한국평생교육평가원 제94회 한국한자검정 일정",
        "provider": "한국평생교육평가원", "source_url": SOURCE_URL,
        "raw_path": str(HTML.relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "source_modified_at": None,
        "sha256": EXPECTED_SHA256, "rows": len(events),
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
        identity = catalog_identity(connection)
        events = build_events(rows, identity)
        if args.do_import:
            import_events(connection, events)
    args.audit_output.write_text(json.dumps({
        "source_url": SOURCE_URL, "source_sha256": EXPECTED_SHA256,
        "qualification_id": QUALIFICATION_ID,
        "partial_accreditation": True, "events": rows,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events)}))


if __name__ == "__main__":
    main()
