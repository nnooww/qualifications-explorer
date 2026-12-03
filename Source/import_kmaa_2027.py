"""Import six published 2027 practical dates for two high-acquisition KMAA registrations."""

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
URL = "https://www.kmaa.or.kr/main/qexa/qexa1.php"
RAW = ROOT / "raw/kmaa_2027_calendar_20261203.html"
AUDIT = ROOT / "audit_kmaa_2027.json"
SOURCE_ID = "kmaa-2027-broadcast-stage-plan"
KST = timezone(timedelta(hours=9))
HASHES = {
    "raw/kmaa_2027_calendar_20261203.html": "72b693ab4f6819c7423ef7f42a2df28c621f22f4ed02326c686881d85410f3d6",
    "raw/pqi_kmaa_stage_2_20261203.html": "70ea6fbd8a2907cc0d4869f10f4af686368cbc10774ad44560dbafb739353d20",
    "raw/pqi_kmaa_broadcast_20261203.html": "3b308193183236b2f4a5699a14db1b96afb8c77a396363295b8f9acdbf341d0a",
}
REGISTRATIONS = {
    "P:2010-0402": ("무대분장사", "2급", "raw/pqi_kmaa_stage_2_20261203.html", "2010-0402"),
    "P:2014-2045": ("방송분장사", "3급,2급,1급", "raw/pqi_kmaa_broadcast_20261203.html", "2014-2045"),
}
EXPECTED_EXAMS = ("2027-01-09", "2027-03-13", "2027-05-08", "2027-07-03", "2027-08-21", "2027-10-30")


def pinned(path: str) -> BeautifulSoup:
    raw = (ROOT / path).read_bytes()
    if hashlib.sha256(raw).hexdigest() != HASHES[path]:
        raise ValueError(f"Source snapshot changed: {path}")
    return BeautifulSoup(raw, "html.parser")


def iso_dates(value: str) -> list[str]:
    year = None
    result = []
    for found in re.finditer(r"(?:(\d{4})년\s*)?(\d{1,2})월\s*(\d{1,2})일", value):
        year = int(found.group(1) or year or 2027)
        result.append(f"{year:04d}-{int(found.group(2)):02d}-{int(found.group(3)):02d}")
    return result


def calendar() -> list[dict]:
    soup = pinned("raw/kmaa_2027_calendar_20261203.html")
    table = next(table for table in soup.find_all("table")
                 if "방송분장사/무대분장사" in table.parent.get_text(" ", strip=True)
                 and "2급 무대분장사" in table.get_text(" ", strip=True))
    rows = []
    round_number = 0
    for tr in table.find_all("tr"):
        cells = [x.get_text(" ", strip=True) for x in tr.find_all(["th", "td"])]
        if cells and re.match(r"2027년 \d+회", cells[0]):
            round_number = int(re.search(r"2027년 (\d+)회", cells[0]).group(1))
        if not cells or cells[0] != "실기":
            continue
        if len(cells) != 4 or not round_number:
            raise ValueError(f"Unexpected KMAA practical row: {cells}")
        registration = iso_dates(cells[1])
        exam, result = iso_dates(cells[2]), iso_dates(cells[3])
        if len(registration) != 2 or len(exam) != 1 or len(result) != 1:
            raise ValueError(f"Incomplete KMAA practical row: {cells}")
        rows.append({"round": round_number, "registration_start": registration[0],
                     "registration_end": registration[1], "exam_date": exam[0],
                     "result_date": result[0]})
    if tuple(row["exam_date"] for row in rows) != EXPECTED_EXAMS:
        raise ValueError("KMAA six practical dates changed")
    return rows


def verify_qualifications(connection: sqlite3.Connection) -> dict[str, int]:
    lower = {}
    for qid, (name, grade, path, number) in REGISTRATIONS.items():
        identity = connection.execute(
            "SELECT name,grade,managing_body,status,registration_number FROM qualification WHERE id=?", (qid,)
        ).fetchone()
        if identity != (name, grade, "사단법인한국분장예술인협회", "등록완료", number):
            raise ValueError(f"Current PQI identity mismatch: {qid}: {identity}")
        soup = pinned(path)
        if number not in soup.get_text(" ", strip=True):
            raise ValueError(f"PQI registration number missing: {qid}")
        rows = []
        for table in soup.find_all("table"):
            if "검정연도" not in table.get_text(" ", strip=True) or "취득자수" not in table.get_text(" ", strip=True):
                continue
            for tr in table.find_all("tr"):
                cells = [x.get_text(" ", strip=True) for x in tr.find_all(["th", "td"])]
                if len(cells) >= 6 and cells[0].isdigit():
                    rows.append((int(cells[0]), cells[1], int(cells[5].replace(",", ""))))
        if qid == "P:2010-0402":
            count = sum(value for year, level, value in rows if year in (2017, 2018, 2019) and level == "2급")
        else:
            count = sum(value for year, level, value in rows if year in (2018, 2019) and level == "3급")
        if count <= 1000:
            raise ValueError(f"Cumulative lower bound below user threshold: {qid} {count}")
        lower[qid] = count
    return lower


def build_events(rows: list[dict]) -> list[dict]:
    events = []
    for qid, (name, grade, _, _) in REGISTRATIONS.items():
        for row in rows:
            event = empty_event(f"{SOURCE_ID}:{qid}:{row['round']}", SOURCE_ID, len(events)+1, name, row)
            event.update(
                source_record_id=f"{qid}:2027-{row['round']}", source_record_url=URL,
                qualification_id=qid, qualification_type="등록민간자격",
                exam_title=f"2027년 {row['round']}회 {name} {grade} 실기",
                exam_kind="정기 자격검정", round_label=f"2027년 {row['round']}회 {grade}",
                phase="practical", phase_raw="실기", schedule_year="2027",
                schedule_year_basis="official_issuer_calendar",
                registration_start=row["registration_start"], registration_end=row["registration_end"],
                exam_date_raw=row["exam_date"], exam_start=row["exam_date"], exam_end=row["exam_date"],
                result_date=row["result_date"],
            )
            events.append(event)
    return events


def apply(connection: sqlite3.Connection, events: list[dict]) -> None:
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID, "title": "2027년 한국분장예술인협회 자격검정 시행공고",
            "provider": "사단법인한국분장예술인협회", "source_url": URL,
            "raw_path": "raw/kmaa_2027_calendar_20261203.html",
            "retrieved_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
            "source_modified_at": None, "sha256": HASHES["raw/kmaa_2027_calendar_20261203.html"],
            "rows": len(events),
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, events)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    rows = calendar()
    with sqlite3.connect(args.database, timeout=30) as connection:
        lower = verify_qualifications(connection)
        events = build_events(rows)
        if args.do_import:
            apply(connection, events)
    AUDIT.write_text(json.dumps({
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "source_url": URL, "source_sha256": HASHES["raw/kmaa_2027_calendar_20261203.html"],
        "pqi_lower_bound": lower, "pqi_source_sha256": {qid: HASHES[data[2]] for qid,data in REGISTRATIONS.items()},
        "practical_rounds": rows, "events": len(events), "imported": args.do_import,
        "written_limitation": "Online written examination is on demand during each registration period; no individual exam day is announced.",
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events), "lower_bound": lower}, ensure_ascii=False))


if __name__ == "__main__":
    main()
