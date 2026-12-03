"""Import the announced December 2026 CS Leaders(관리사) round."""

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
RAW = ROOT / "raw" / "kie_cs_leaders_2027_page.html"
AUDIT = ROOT / "audit_kie_cs_december_2026.json"
SOURCE_ID = "kie-cs-leaders-2026-december"
SOURCE_URL = "https://www.kie.or.kr/kiehomepage/fc/licenceCSLeadersG2?licence=CSLeaders"
SHA256 = "296a26016242d5a9b4ce01b9f50624573736084a4dd35cfcbfa8a03d6db61363"
QID = "P:2008-0045"
NAME = "CS Leaders(관리사)"


def official_row() -> dict:
    raw = RAW.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SHA256:
        raise ValueError("Reviewed KIE CS Leaders page changed")
    soup = BeautifulSoup(raw, "html.parser")
    if "국가공인 CS Leaders(관리사)" not in soup.get_text(" ", strip=True):
        raise ValueError("Expected official CS Leaders schedule")
    rows = []
    for tr in soup.find_all("tr"):
        cells = [c.get_text(" ", strip=True) for c in
                 tr.find_all(["th", "td"], recursive=False)]
        if cells and cells[0] == "제26-12회":
            rows.append(cells)
    expected = ["제26-12회", "2026년 11월 23일 ~ 2026년 12월 06일",
                "12월 13일", "12월 18일"]
    if rows != [expected]:
        raise ValueError(f"KIE CS Leaders December row changed: {rows}")
    return {"round": "제26-12회", "registration_start": "2026-11-23",
            "registration_end": "2026-12-06", "exam_date": "2026-12-13",
            "result_date": "2026-12-18"}


def catalog_identity(connection: sqlite3.Connection) -> None:
    row = connection.execute(
        "SELECT id,name,family,managing_body,status,registration_number,accredited "
        "FROM qualification WHERE id=?", (QID,),
    ).fetchone()
    expected = (QID, NAME, "private", "(사)한국정보평가협회", "등록완료",
                "2008-0045", "공인")
    if row != expected:
        raise ValueError(f"KIE CS Leaders PQI identity changed: {row}")


def build_event(row: dict) -> dict:
    event = empty_event(f"{SOURCE_ID}:1", SOURCE_ID, 1, NAME, row)
    event.update(
        source_record_id="CSLeaders:26-12", source_record_url=SOURCE_URL,
        qualification_id=QID, qualification_type="공인민간자격",
        exam_title="CS Leaders(관리사) 제26-12회 시험",
        exam_kind="정기시험", round_label=row["round"],
        phase="unspecified", phase_raw="시험",
        schedule_year="2026", schedule_year_basis="official_issuer_schedule",
        registration_start=row["registration_start"], registration_end=row["registration_end"],
        online_registration_raw=f"{row['registration_start']}~{row['registration_end']}",
        online_registration_start=row["registration_start"],
        online_registration_end=row["registration_end"],
        exam_date_raw=row["exam_date"], exam_start=row["exam_date"],
        exam_end=row["exam_date"], result_date=row["result_date"],
    )
    return event


def import_event(connection: sqlite3.Connection, event: dict) -> None:
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "한국정보평가협회 CS Leaders(관리사) 제26-12회 일정",
            "provider": "(사)한국정보평가협회", "source_url": SOURCE_URL,
            "raw_path": str(RAW.relative_to(ROOT)).replace("\\", "/"),
            "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
            "source_modified_at": None, "sha256": SHA256, "rows": 1,
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.execute(INSERT_EVENT, event)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    row = official_row()
    with sqlite3.connect(args.database, timeout=30) as connection:
        catalog_identity(connection)
        event = build_event(row)
        if args.do_import:
            import_event(connection, event)
    args.audit_output.write_text(json.dumps({
        "official_source": SOURCE_URL, "raw_sha256": SHA256,
        "qualification_id": QID, "event": row, "imported": args.do_import,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": 1}))


if __name__ == "__main__":
    main()
