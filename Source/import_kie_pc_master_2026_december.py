"""Import the two published December 2026 PC Master(정비사) test stages."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw" / "kie_pc_master_2026_december_20261203.html"
AUDIT = ROOT / "audit_kie_pc_master_2026_december.json"
SOURCE_ID = "kie-pc-master-2026-december"
SOURCE_URL = "https://www.kie.or.kr/kiehomepage/fc/licencePCMasterG2?licence=PCMaster"
PQI_URL = "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=85"
SHA256 = "bc3712c0023456ed3e6403ef6c318f46341231b924118084bbc421b01125bbe5"
QID = "P:2008-0043"
NAME = "PC Master(정비사)"


def official_rows() -> list[dict]:
    raw = RAW.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SHA256:
        raise ValueError("Reviewed KIE PC Master page changed")
    soup = BeautifulSoup(raw, "html.parser")
    if "국가공인 PC Master(정비사)" not in soup.get_text(" ", strip=True):
        raise ValueError("Expected official PC Master schedule")
    rows = []
    for tr in soup.find_all("tr"):
        cells = [cell.get_text(" ", strip=True) for cell in
                 tr.find_all(["th", "td"], recursive=False)]
        if len(cells) == 5 and cells[:2] == ["제26-7회", "1차"]:
            rows.append(cells)
        if len(cells) == 4 and cells[0] == "2차" and cells[1].startswith("2026년 11월 23일"):
            rows.append(["제26-7회", *cells])
    if len(rows) != 2 or {row[1] for row in rows} != {"1차", "2차"}:
        raise ValueError(f"Expected two distinct December PC Master stages, got {rows}")
    expected = ["2026년 11월 23일 ~ 2026년 12월 06일", "12월 13일", "12월 18일"]
    for row in rows:
        if row[2:] != expected:
            raise ValueError(f"PC Master official date changed: {row}")
    if (date(2026, 12, 13).weekday(), date(2026, 12, 18).weekday()) != (6, 4):
        raise ValueError("PC Master weekday mismatch")
    return [{
        "round": "제26-7회", "stage": row[1],
        "registration_start": "2026-11-23", "registration_end": "2026-12-06",
        "exam_date": "2026-12-13", "result_date": "2026-12-18",
    } for row in rows]


def catalog_identity(connection: sqlite3.Connection) -> None:
    actual = connection.execute(
        "SELECT id,name,family,managing_body,status,registration_number,accredited "
        "FROM qualification WHERE id=?", (QID,),
    ).fetchone()
    expected = (QID, NAME, "private", "(사)한국정보평가협회", "등록완료", "2008-0043", "공인")
    if actual != expected:
        raise ValueError(f"PC Master PQI identity changed: {actual}")


def build_events(rows: list[dict]) -> list[dict]:
    events = []
    for index, row in enumerate(rows, 1):
        event = empty_event(f"{SOURCE_ID}:{row['stage']}", SOURCE_ID, index, NAME, row)
        event.update(
            source_record_id=f"26-7:{row['stage']}", source_record_url=SOURCE_URL,
            qualification_id=QID, qualification_type="공인민간자격",
            exam_title=f"PC Master(정비사) 제26-7회 {row['stage']}",
            exam_kind="정기시험", round_label="제26-7회",
            phase="unspecified", phase_raw=row["stage"],
            schedule_year="2026", schedule_year_basis="official_issuer_schedule",
            registration_start=row["registration_start"],
            registration_end=row["registration_end"],
            online_registration_raw=f"{row['registration_start']}~{row['registration_end']}",
            online_registration_start=row["registration_start"],
            online_registration_end=row["registration_end"],
            exam_date_raw=row["exam_date"], exam_start=row["exam_date"],
            exam_end=row["exam_date"], result_date=row["result_date"],
        )
        events.append(event)
    return events


def import_events(connection: sqlite3.Connection, events: list[dict]) -> None:
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "한국정보평가협회 PC Master(정비사) 제26-7회 일정",
            "provider": "(사)한국정보평가협회", "source_url": SOURCE_URL,
            "raw_path": str(RAW.relative_to(ROOT)).replace("\\", "/"),
            "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
            "source_modified_at": None, "sha256": SHA256, "rows": len(events),
        })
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
        catalog_identity(connection)
        events = build_events(rows)
        if args.do_import:
            import_events(connection, events)
    args.audit_output.write_text(json.dumps({
        "official_source": SOURCE_URL, "registration_source": PQI_URL,
        "raw_sha256": SHA256, "qualification_id": QID, "events": rows,
        "cumulative_acquisition_note": "PQI displays more than 1,000 awards during 2019–2025 alone.",
        "imported": args.do_import,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events)}))


if __name__ == "__main__":
    main()
