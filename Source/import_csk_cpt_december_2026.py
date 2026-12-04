"""Import two announced December 2026 Creative Programming (CPT) sittings.

The issuer's registration page lists currently open sittings. Both its HTML
and the issuer's registration-number page are pinned below so the dates and
PQI identity can be rechecked after the live list changes.
"""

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
SCHEDULE_RAW = ROOT / "raw" / "csk_cpt_registration_20261204.html"
IDENTITY_RAW = ROOT / "raw" / "csk_qualification_register_20261204.html"
AUDIT = ROOT / "audit_csk_cpt_december_2026.json"
SCHEDULE_SHA256 = "35ee5b4823a917468dad901cc6154ad3c4b70b477fe25ea7aa4dc1e8fb2dacf4"
IDENTITY_SHA256 = "33e96c721b5c2569dc0c1d8cec91f16999e5c2175db1b5c163f7660adf79b10a"
SCHEDULE_URL = "https://csk.or.kr/usraccept1.do"
IDENTITY_URL = "https://csk.or.kr/businessall.do"
SOURCE_ID = "csk-cpt-2026-december-registration"
QID = "P:2014-2181"
NAME = "창의프로그래밍능력평가"
ISSUER = "(사)한국정보통신능력개발원"
KST = timezone(timedelta(hours=9))


def pinned_source(path: Path, sha256: str) -> bytes:
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != sha256:
        raise ValueError(f"Reviewed official CSK source changed: {path.name}")
    return raw


def official_rows() -> list[dict]:
    identity = BeautifulSoup(pinned_source(IDENTITY_RAW, IDENTITY_SHA256), "html.parser")
    matching_identity = [tr for tr in identity.find_all("tr")
                         if NAME in tr.get_text(" ", strip=True)
                         and "2014-2181" in tr.get_text(" ", strip=True)]
    if len(matching_identity) != 1 or ISSUER not in identity.get_text(" ", strip=True):
        raise ValueError("CPT registration number or issuer does not match official page")

    schedule = BeautifulSoup(pinned_source(SCHEDULE_RAW, SCHEDULE_SHA256), "html.parser")
    rows = []
    for tr in schedule.find_all("tr"):
        cells = [cell.get_text(" ", strip=True) for cell in tr.find_all("td", recursive=False)]
        if len(cells) != 6 or cells[3] != NAME:
            continue
        date_match = re.fullmatch(r"(\d{4})년\s*(\d{1,2})월\s*(\d{1,2})일", cells[0])
        time_match = re.fullmatch(r"(\d{2}:\d{2})\s*~\s*(\d{2}:\d{2})", cells[1])
        registration_match = re.fullmatch(
            r"(\d{4}-\d{2}-\d{2})\s*~\s*(\d{4}-\d{2}-\d{2})", cells[4],
        )
        link = tr.find("a", onclick=True)
        onclick = link.get("onclick", "") if link else ""
        code_match = re.search(
            r"goPage\('CPT','(\d{4})','(\d{2})','1'\s*,'(\d{8})','창의프로그래밍능력평가'\)",
            onclick,
        )
        if not (date_match and time_match and registration_match and code_match):
            raise ValueError(f"Unrecognized CPT registration row: {cells}")
        exam_date = date(*(int(piece) for piece in date_match.groups())).isoformat()
        registration_start, registration_end = registration_match.groups()
        if (exam_date.replace("-", "") != code_match[3]
                or cells[2] != code_match[1]
                or not registration_start <= registration_end < exam_date):
            raise ValueError(f"CPT registration identity or date order changed: {cells}")
        rows.append({
            "round": cells[2], "session_code": code_match[2],
            "registration_start": registration_start,
            "registration_end": registration_end,
            "exam_date": exam_date, "exam_start_time": time_match[1],
            "exam_end_time": time_match[2],
        })
    if len(rows) != 2 or len({row["exam_date"] for row in rows}) != 2:
        raise ValueError(f"Expected two different official CPT sittings: {rows}")
    return sorted(rows, key=lambda row: row["exam_date"])


def catalog_identity(connection: sqlite3.Connection) -> None:
    actual = connection.execute(
        "SELECT id,name,family,managing_body,status,registration_number "
        "FROM qualification WHERE id=?", (QID,),
    ).fetchone()
    expected = (QID, NAME, "private", ISSUER, "등록완료", "2014-2181")
    if actual != expected:
        raise ValueError(f"CPT PQI identity changed: {actual}")
    count = connection.execute(
        "SELECT annual_reported_count FROM private_acquisition_evidence "
        "WHERE qualification_id=? AND period_year=2025", (QID,),
    ).fetchone()
    if count is None or count[0] <= 1000:
        raise ValueError("CPT annual acquisitions no longer prove cumulative >1,000")


def build_events(rows: list[dict]) -> list[dict]:
    events = []
    for index, row in enumerate(rows, 1):
        exam_day = row["exam_date"]
        event = empty_event(f"{SOURCE_ID}:{exam_day}", SOURCE_ID, index, NAME, row)
        event.update(
            source_record_id=f"CPT:{row['round']}:{row['session_code']}:{exam_day}",
            source_record_url=SCHEDULE_URL,
            qualification_id=QID, qualification_type="등록민간자격",
            exam_title=f"{row['round']}회 {NAME} ({row['exam_start_time']}~{row['exam_end_time']})",
            exam_kind="정기시험", round_label=f"{row['round']}회",
            phase="unspecified", phase_raw="시험",
            schedule_year=exam_day[:4], schedule_year_basis="issuer_registration_page",
            registration_start=row["registration_start"],
            registration_end=row["registration_end"],
            online_registration_raw=f"{row['registration_start']}~{row['registration_end']}",
            online_registration_start=row["registration_start"],
            online_registration_end=row["registration_end"],
            exam_date_raw=exam_day, exam_start=exam_day, exam_end=exam_day,
            exam_start_time=row["exam_start_time"],
        )
        events.append(event)
    return events


def import_events(connection: sqlite3.Connection, events: list[dict]) -> None:
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID, "title": "한국정보통신능력개발원 2612회 CPT 접수 일정",
            "provider": ISSUER, "source_url": SCHEDULE_URL,
            "raw_path": str(SCHEDULE_RAW.relative_to(ROOT)).replace("\\", "/"),
            "retrieved_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
            "source_modified_at": None, "sha256": SCHEDULE_SHA256,
            "rows": len(events),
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
        "schedule_url": SCHEDULE_URL, "schedule_sha256": SCHEDULE_SHA256,
        "identity_url": IDENTITY_URL, "identity_sha256": IDENTITY_SHA256,
        "qualification_id": QID, "2025_acquisitions": 2092,
        "result_date_note": "The registration list does not publish result dates.",
        "events": rows, "imported": args.do_import,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
