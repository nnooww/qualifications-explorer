"""Import Korean Language Society's two remaining 2026 occasional Hanja tests.

The official page explicitly limits both sessions to grades 4 through 8.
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
HTML = ROOT / "raw" / "hanja_re_2026_occasional.html"
AUDIT = ROOT / "audit_hanja_eomun_2026_fall.json"
SOURCE_ID = "eomun-hanja-2026-occasional"
SOURCE_URL = "https://www.hanja.re.kr/kccpt/apply/eaEveryExam.do"
EXPECTED_SHA256 = "5159104011cf5bc2ba1f899944ee6af643ff2e4a44be0fbce6211076ce557e6c"
QUALIFICATION_ID = "P:2008-0645"
GRADES = ("4급", "4급II", "5급", "5급II", "6급", "6급II", "7급", "7급II", "8급")


def official_rows() -> list[dict]:
    raw = HTML.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED_SHA256:
        raise ValueError("Official Hanja source changed; review dates before importing")
    page = BeautifulSoup(raw.decode("utf-8"), "html.parser")
    rows = []
    for tr in page.find_all("tr"):
        cells = [td.get_text(" ", strip=True) for td in tr.find_all("td", recursive=False)]
        if len(cells) != 7 or cells[1] not in {"제21회", "제22회"}:
            continue
        if cells[0] != "2026년":
            raise ValueError(f"Unexpected Hanja year: {cells[0]}")
        reg = re.fullmatch(r"(\d{4}-\d\d-\d\d)\(Mon\)~(\d{4}-\d\d-\d\d)\(Fri\)", cells[2])
        exam = re.fullmatch(r"(\d{4}-\d\d-\d\d)\(Sat\)", cells[3])
        result = re.fullmatch(r"(\d{4}-\d\d-\d\d)\(Fri\)", cells[5])
        if not reg or not exam or not result or cells[4] not in {"11:00", "14:00"}:
            raise ValueError("Unexpected Hanja registration, exam, or result format")
        grades = tuple(cells[6].split("·"))
        if grades != GRADES:
            raise ValueError(f"Unexpected Hanja eligible grades: {grades}")
        row = {
            "round": int(cells[1][1:-1]),
            "registration_start": reg[1], "registration_end": reg[2],
            "exam_date": exam[1], "exam_time": cells[4], "result_date": result[1],
            "eligible_grades": list(grades),
        }
        if not (date.fromisoformat(row["registration_start"])
                < date.fromisoformat(row["registration_end"])
                < date.fromisoformat(row["exam_date"])
                < date.fromisoformat(row["result_date"])):
            raise ValueError("Hanja date order is invalid")
        rows.append(row)
    if [(row["round"], row["exam_time"]) for row in rows] != [(21, "11:00"), (22, "14:00")]:
        raise ValueError("Expected distinct 21st and 22nd occasional sessions")
    if any(row["exam_date"] != "2026-12-19" for row in rows):
        raise ValueError("Reviewed 2026 Hanja date changed")
    return rows


def catalog_identity(connection: sqlite3.Connection) -> dict:
    connection.row_factory = sqlite3.Row
    row = connection.execute(
        "SELECT id,name,family,managing_body,status,registration_number FROM qualification WHERE id=?",
        (QUALIFICATION_ID,),
    ).fetchone()
    identity = dict(row) if row else None
    expected = {
        "id": QUALIFICATION_ID, "name": "한자능력급수", "family": "private",
        "managing_body": "(사)한국어문회", "status": "등록완료",
        "registration_number": "2008-0645",
    }
    if identity != expected:
        raise ValueError(f"Korean Language Society PQI identity changed: {identity}")
    return identity


def build_events(rows: list[dict], identity: dict) -> list[dict]:
    events = []
    for row in rows:
        event = empty_event(f"{SOURCE_ID}:{row['round']}", SOURCE_ID, row["round"], identity["name"], row)
        event.update(
            source_record_id=f"2026:occasional:{row['round']}", source_record_url=SOURCE_URL,
            qualification_id=QUALIFICATION_ID, qualification_type="등록민간자격",
            exam_title=f"제{row['round']}회 수시 전국한자능력검정시험 (4급~8급)",
            exam_kind="수시시험, 4급~8급 한정", round_label=f"제{row['round']}회 수시 (4급~8급 한정)",
            phase="unspecified", phase_raw="수시검정, 4급~8급 한정",
            schedule_year="2026", schedule_year_basis="official_issuer_schedule",
            registration_start=row["registration_start"], registration_end=row["registration_end"],
            online_registration_raw=f"{row['registration_start']}~{row['registration_end']}",
            online_registration_start=row["registration_start"],
            online_registration_end=row["registration_end"],
            exam_date_raw=row["exam_date"], exam_start=row["exam_date"], exam_end=row["exam_date"],
            exam_start_time=row["exam_time"], result_date=row["result_date"],
        )
        events.append(event)
    return events


def import_events(connection: sqlite3.Connection, events: list[dict]) -> None:
    source = {
        "id": SOURCE_ID, "title": "2026년 한국어문회 수시 전국한자능력검정시험 일정",
        "provider": "(사)한국어문회", "source_url": SOURCE_URL,
        "raw_path": str(HTML.relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "source_modified_at": None, "sha256": EXPECTED_SHA256, "rows": len(events),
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
        "scope": "Only grades 4 through 8, including II grades; two distinct sessions",
        "events": rows,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events)}))


if __name__ == "__main__":
    main()
