"""Import KIE's published December 2026 and January 2027 개인정보보호사 dates."""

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
SCHEDULE = ROOT / "raw" / "kie_privacy_schedule_20261203.html"
ACQUISITIONS = ROOT / "raw" / "pqi_privacy_acquisition_20261203.html"
AUDIT = ROOT / "audit_kie_privacy_2026_2027.json"
SOURCE_ID = "kie-privacy-2026-2027"
SOURCE_URL = "https://www.kie.or.kr/kiehomepage/fc/licenceSchedule"
PQI_URL = "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=3618"
SCHEDULE_SHA256 = "7db86c84f34db8b906f06115af7da2888fedfb742b0d01cb1501561b17068012"
PQI_SHA256 = "6234cb26519312f8d2c407773c6da04330b65721704d257a541d15cc5323310a"
QID = "P:2011-0713"
NAME = "개인정보보호사"
EXPECTED = {
    "제26-12회": ("2026년 11월 23일 ~ 2026년 12월 06일", "12월 13일", "12월 18일",
                 "2026-11-23", "2026-12-06", "2026-12-13", "2026-12-18"),
    "제27-1회": ("2026년 12월 21일 ~ 2026년 12월 29일", "01월 10일", "01월 15일",
                "2026-12-21", "2026-12-29", "2027-01-10", "2027-01-15"),
}


def _verified_soup(path: Path, expected_sha: str) -> BeautifulSoup:
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected_sha:
        raise ValueError(f"Reviewed official page changed: {path.name}")
    return BeautifulSoup(raw, "html.parser")


def acquisition_evidence() -> dict:
    soup = _verified_soup(ACQUISITIONS, PQI_SHA256)
    visible = soup.get_text(" ", strip=True)
    if "2011-0713" not in visible or NAME not in visible or "(사)한국정보평가협회" not in visible:
        raise ValueError("PQI registration identity changed")
    by_year: dict[int, int] = {}
    for tr in soup.find_all("tr"):
        cells = [cell.get_text(" ", strip=True) for cell in
                 tr.find_all(["th", "td"], recursive=False)]
        if len(cells) == 7 and cells[0].isdigit() and 2012 <= int(cells[0]) <= 2025:
            year = int(cells[0])
            if year in by_year:
                raise ValueError(f"Duplicate PQI acquisition year {year}")
            by_year[year] = int(cells[5].replace(",", ""))
    if set(by_year) != set(range(2012, 2026)):
        raise ValueError(f"Unexpected PQI acquisition years: {by_year}")
    total = sum(by_year.values())
    if total != 1277:
        raise ValueError(f"Reviewed PQI annual rows changed: {total}")
    best_year, best_count = max(by_year.items(), key=lambda item: item[1])
    return {
        "reported_sum_of_annual_rows": total,
        "largest_single_year": {"year": best_year, "acquirers": best_count},
        "cumulative_distinct_over_1000_verified": best_count > 1000,
    }


def official_rows() -> list[dict]:
    soup = _verified_soup(SCHEDULE, SCHEDULE_SHA256)
    text = soup.get_text(" ", strip=True)
    if not re.search(r"국가공인 CS Leaders\(관리사\)\s*/\s*개인정보보호사\s*/\s*CS 설계사", text):
        raise ValueError("Privacy qualification not covered by KIE joint schedule")
    rows = []
    for tr in soup.find_all("tr"):
        cells = [cell.get_text(" ", strip=True) for cell in
                 tr.find_all(["th", "td"], recursive=False)]
        if cells and cells[0] in EXPECTED:
            rows.append(cells)
    if len(rows) != 2 or {r[0] for r in rows} != set(EXPECTED):
        raise ValueError(f"Expected KIE December and January privacy rows: {rows}")
    parsed = []
    for label, registration, exam, result in rows:
        expected = EXPECTED[label]
        if (registration, exam, result) != expected[:3]:
            raise ValueError(f"KIE date changed for {label}")
        start, end, exam_day, result_day = expected[3:]
        if not date.fromisoformat(start) < date.fromisoformat(end) < date.fromisoformat(exam_day) < date.fromisoformat(result_day):
            raise ValueError(f"KIE date order invalid for {label}")
        parsed.append({
            "round": label, "registration_start": start, "registration_end": end,
            "exam_date": exam_day, "result_date": result_day,
        })
    return parsed


def catalog_identity(connection: sqlite3.Connection) -> None:
    row = connection.execute(
        "SELECT id,name,family,managing_body,status,registration_number "
        "FROM qualification WHERE id=?", (QID,),
    ).fetchone()
    expected = (QID, NAME, "private", "(사)한국정보평가협회", "등록완료", "2011-0713")
    if row != expected:
        raise ValueError(f"Privacy PQI catalog identity changed: {row}")


def build_events(rows: list[dict]) -> list[dict]:
    events = []
    for index, row in enumerate(rows, 1):
        event = empty_event(f"{SOURCE_ID}:{row['round']}", SOURCE_ID, index, NAME, row)
        event.update(
            source_record_id=row["round"], source_record_url=SOURCE_URL,
            qualification_id=QID, qualification_type="등록민간자격",
            exam_title=f"개인정보보호사 {row['round']} 필기시험",
            exam_kind="정기시험", round_label=row["round"],
            phase="written", phase_raw="필기시험",
            schedule_year="2027" if row["exam_date"].startswith("2027") else "2026",
            schedule_year_basis="official_issuer_schedule",
            registration_start=row["registration_start"], registration_end=row["registration_end"],
            online_registration_raw=f"{row['registration_start']}~{row['registration_end']}",
            online_registration_start=row["registration_start"],
            online_registration_end=row["registration_end"],
            exam_date_raw=row["exam_date"], exam_start=row["exam_date"],
            exam_end=row["exam_date"], result_date=row["result_date"],
        )
        events.append(event)
    return events


def import_events(connection: sqlite3.Connection, events: list[dict]) -> None:
    if not acquisition_evidence()["cumulative_distinct_over_1000_verified"]:
        raise ValueError("Official cumulative distinct acquirers >1,000 not verified; import held")
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID, "title": "한국정보평가협회 개인정보보호사 정시 일정",
            "provider": "(사)한국정보평가협회", "source_url": SOURCE_URL,
            "raw_path": str(SCHEDULE.relative_to(ROOT)).replace("\\", "/"),
            "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
            "source_modified_at": None, "sha256": SCHEDULE_SHA256, "rows": len(events),
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, events)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    evidence = acquisition_evidence()
    rows = official_rows()
    with sqlite3.connect(args.database, timeout=30) as connection:
        catalog_identity(connection)
        events = build_events(rows)
        if args.do_import:
            import_events(connection, events)
    args.audit_output.write_text(json.dumps({
        "official_schedule": SOURCE_URL, "pqi_registration": PQI_URL,
        "schedule_sha256": SCHEDULE_SHA256, "pqi_sha256": PQI_SHA256,
        "acquisition_evidence": evidence, "qualification_id": QID,
        "events": rows, "imported": args.do_import,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events),
                      "acquisition_evidence": evidence}))


if __name__ == "__main__":
    main()
