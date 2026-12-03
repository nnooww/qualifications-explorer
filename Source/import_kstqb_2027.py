"""Import KSTQB's published 2026–27 regular and special test dates.

Only the three locally registered qualifications with a direct name match are
linked. ISTQB and IREB certificates, and Gen-AIT Add-on, are different awards.
The source publishes applications and exam days but not result dates.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw" / "kstqb_annual_2027_20261203.html"
AUDIT = ROOT / "audit_kstqb_2027.json"
SOURCE_ID = "kstqb-2026-2027-annual"
SOURCE_URL = "https://kstqb.org/test/test_day.asp?bbs_code=12&chk=1&ndate=2027-01-01"
SHA256 = "d835d31846132986d57f8b5970a3020b2f000554cff4c074bba46bb32211e0a3"
PROVIDER = "사단법인 케이에스티큐비"
IDENTITIES = {
    "basic": ("P:2017-003044", "KSTQBSW테스팅BasicLevel자격시험", "2017-003044"),
    "iso29119": ("P:2017-005241", "KSTQB ISO 29119 SW 테스팅 국제표준", "2017-005241"),
    "genait": ("P:2025-004539", "KSTQB생성형AI활용테스팅", "2025-004539"),
}
ROW = re.compile(r"(20\d{2}-\d{2}-\d{2})\s*~\s*(20\d{2}-\d{2}-\d{2})")
ROUND = re.compile(r"(\d+)회")
WEEKDAYS = "월화수목금토일"


def official_rows() -> list[dict]:
    raw = RAW.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SHA256:
        raise ValueError("Reviewed KSTQB official annual table changed")
    soup = BeautifulSoup(raw, "html.parser")
    tables = [table for table in soup.find_all("table")
              if "2027-12-15" in table.get_text(" ", strip=True)
              and "2027-02-03" in table.get_text(" ", strip=True)]
    if len(tables) != 1:
        raise ValueError("Expected one KSTQB 2027 annual table")
    rows = []
    for tr in tables[0].find_all("tr"):
        cells = [cell.get_text(" ", strip=True)
                 for cell in tr.find_all(["th", "td"], recursive=False)]
        if len(cells) != 4 or not re.fullmatch(r"20\d{2}-\d{2}-\d{2}", cells[0]):
            continue
        day, weekday, title, registration = cells
        if title.startswith("KSTQB Basic Level (KSTQB CTBL)"):
            kind = "basic"
        elif title.startswith("KSTQB ISO 29119 "):
            kind = "iso29119"
        elif title.startswith("KSTQB 생성형 AI 활용 테스팅(Gen-AIT)"):
            kind = "genait"
        else:
            continue
        match = ROW.fullmatch(registration)
        round_match = ROUND.search(title)
        if not match or not round_match:
            raise ValueError(f"KSTQB calendar row changed: {cells}")
        start, end = match.groups()
        exam_day = date.fromisoformat(day)
        if (WEEKDAYS[exam_day.weekday()] != weekday
                or not date.fromisoformat(start) <= date.fromisoformat(end) < exam_day):
            raise ValueError(f"KSTQB calendar has inconsistent dates: {cells}")
        rows.append({
            "kind": kind,
            "qualification_id": IDENTITIES[kind][0],
            "round": int(round_match.group(1)),
            "special": "특별" in title,
            "exam_title": title,
            "registration_start": start,
            "registration_end": end,
            "exam_date": day,
        })
    expected = Counter({"basic": 3, "iso29119": 5, "genait": 7})
    if Counter(row["kind"] for row in rows) != expected:
        raise ValueError(f"KSTQB linked qualification rows changed: {rows}")
    if not any(row["kind"] == "genait" and row["special"]
               and row["exam_date"] == "2027-02-16" for row in rows):
        raise ValueError("KSTQB February special AI test missing")
    if len({(row["kind"], row["exam_date"]) for row in rows}) != len(rows):
        raise ValueError("Duplicate KSTQB qualification and exam date")
    return rows


def catalog_identities(connection: sqlite3.Connection) -> None:
    for qid, name, registration in IDENTITIES.values():
        row = connection.execute(
            "SELECT id,name,managing_body,status,registration_number,family "
            "FROM qualification WHERE id=?", (qid,),
        ).fetchone()
        expected = (qid, name, PROVIDER, "등록완료", registration, "private")
        if row != expected:
            raise ValueError(f"KSTQB PQI identity changed for {qid}: {row}")


def build_events(rows: list[dict]) -> list[dict]:
    events = []
    for index, row in enumerate(rows, 1):
        kind = row["kind"]
        day = row["exam_date"]
        event = empty_event(f"{SOURCE_ID}:{kind}:{day}", SOURCE_ID, index,
                            IDENTITIES[kind][1], row)
        event.update(
            source_record_id=f"{kind}:{day}",
            source_record_url=SOURCE_URL,
            qualification_id=row["qualification_id"],
            qualification_type="등록민간자격",
            exam_title=row["exam_title"],
            exam_kind="특별시험" if row["special"] else "정기시험",
            round_label=f"제{row['round']}회" + (" 특별" if row["special"] else ""),
            phase="unspecified", phase_raw="시험",
            schedule_year=day[:4], schedule_year_basis="official_issuer_annual_timetable",
            registration_start=row["registration_start"],
            registration_end=row["registration_end"],
            online_registration_raw=f"{row['registration_start']}~{row['registration_end']}",
            online_registration_start=row["registration_start"],
            online_registration_end=row["registration_end"],
            exam_date_raw=day, exam_start=day, exam_end=day,
        )
        events.append(event)
    return events


def import_events(connection: sqlite3.Connection, events: list[dict]) -> None:
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "KSTQB 2026~2027 정기 및 특별 시험 일정",
            "provider": PROVIDER,
            "source_url": SOURCE_URL,
            "raw_path": str(RAW.relative_to(ROOT)).replace("\\", "/"),
            "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
            "source_modified_at": None,
            "sha256": SHA256,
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
        catalog_identities(connection)
        events = build_events(rows)
        if args.do_import:
            import_events(connection, events)
    args.audit_output.write_text(json.dumps({
        "checked_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "official_source": SOURCE_URL,
        "raw_sha256": SHA256,
        "qualification_ids": {kind: identity[0] for kind, identity in IDENTITIES.items()},
        "events": rows,
        "result_date_limit": "The official annual table does not publish exact result dates.",
        "excluded_other_certificates": ["ISTQB", "IREB", "KSTQB Gen-AIT Add-on"],
        "imported": args.do_import,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events)}))


if __name__ == "__main__":
    main()
