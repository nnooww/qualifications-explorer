"""Verify and optionally import three issuer-dated December 2026 cafe barista exams.

The issuer schedule includes many more December rows, but only the three rows
on its homepage explicitly print the year. This importer does not guess years
for the month/day-only rows or use training-course dates as examination dates.
The individual exam rows omit a registration number; the mapping to the older
2012 registration relies on this site's qualification registry and association
branding. PQI separately lists a newer same-name corporate registration.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
HOME = ROOT / "raw/ncook_home_20261206_private_high_agent.html"
SCHEDULE = ROOT / "raw/ncook_schedule_20261206_private_high_agent.html"
REGISTRATION = ROOT / "raw/ncook_registration_20261206_private_high_agent.html"
PQI = ROOT / "raw/pqi_cafe_barista_2012_1118_20261206_private_high_agent.html"
PQI_OTHER = ROOT / "raw/pqi_cafe_barista_2026_008501_20261206_private_high_agent.html"
AUDIT = ROOT / "audit_ncook_cafe_barista_dec2026_private_high_agent.json"
HOME_URL = "http://ncook.org/"
SCHEDULE_URL = "http://ncook.org/contents/schedule/"
REGISTRATION_URL = "http://ncook.org/contents/information/state.php"
PQI_URL = "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?searchQulId=5790"
PQI_OTHER_URL = "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?searchQulId=147097"
SOURCE_ID = "ncook-cafe-barista-dec2026-private-high-agent"
QID = "P:2012-1118"
ISSUER = "(사)한국식음료외식조리교육협회"
EXPECTED_ROUNDS = {"4054", "4055", "4056"}
HASHES = {
    HOME: "4ba1b2b857f5456f9e99205ad49902dd2df9ceaf0e572734e85d84f7aba7bb23",
    SCHEDULE: "bff7f1c794da7fb281215bab71bb6df9fa8024659a33e4e610bdc0f7de53c1ad",
    REGISTRATION: "73eb724cdc12a5e233f88457860e07fd66c9c4ec0060ba95335419ec88cbea7d",
    PQI: "d6d1dc461238add7236b72d87ee73c86fe02cc7ee3f542c9944b8eac8d0e77af",
    PQI_OTHER: "df4c14e6c2fbd062714f4730989b1b418be3bf2f4b581b5f58ac3969db550807",
}
TITLE = re.compile(r"^카페바리스타(?P<grade>[12])급-(?P<phase>필기|실기)\((?P<round>\d+)\)\s*\((?P<venue>[^)]+)\)$")
MMDD_PERIOD = re.compile(r"^(\d{2})\.(\d{2})\s*~\s*(\d{2})\.(\d{2})$")


def _text(path: Path) -> BeautifulSoup:
    actual = hashlib.sha256(path.read_bytes()).hexdigest()
    if actual != HASHES[path]:
        raise ValueError(f"Reviewed official source changed: {path.name}: {actual}")
    return BeautifulSoup(path.read_bytes(), "html.parser")


def _month_day(value: str) -> str:
    return datetime.fromisoformat(value).strftime("%m.%d")


def verify_official_sources() -> list[dict]:
    home, schedule, registration, pqi, pqi_other = (
        _text(path) for path in (HOME, SCHEDULE, REGISTRATION, PQI, PQI_OTHER)
    )
    home_text = home.get_text(" ", strip=True)
    if ("(사)한국식음료외식조리교육협회" not in home_text
            or "고유번호 : 106-82-11868" not in home_text):
        raise ValueError("Issuer homepage is no longer branded by the registered association")
    registration_text = registration.get_text(" ", strip=True)
    if "2012-1118 카페바리스타(1,2급) 필기.실기" not in registration_text:
        raise ValueError("Issuer's qualification number, grades, or phases changed")
    pqi_text = pqi.get_text(" ", strip=True)
    if ("자격명 카페바리스타 (Cafe Barista) 자격발급기관" not in pqi_text
            or "등록번호 2012-1118" not in pqi_text
            or "한국식음료외식조리교육협회" not in pqi_text):
        raise ValueError("PQI's registered qualification identity changed")
    grade_rows = {tr.get_text(" ", strip=True) for tr in pqi.find_all("tr")
                  if tr.get_text(" ", strip=True).startswith("2025 ")}
    if "2025 2급 75 1,544 1,544 1,509 97.73" not in grade_rows:
        raise ValueError("PQI's 2025 2급 acquisition count changed")
    other_text = pqi_other.get_text(" ", strip=True)
    if ("등록번호 2026-008501" not in other_text
            or "자격발급기관 (주)한국식음료외식조리교육협회" not in other_text
            or "홈페이지 ncook.org" not in other_text):
        raise ValueError("The separate same-name PQI registration changed")

    schedule_rows = {}
    for tr in schedule.find_all("tr"):
        cells = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
        for round_number in EXPECTED_ROUNDS:
            if cells and f"({round_number})" in cells[0]:
                if round_number in schedule_rows:
                    raise ValueError(f"Duplicate issuer schedule round {round_number}")
                schedule_rows[round_number] = cells
    if set(schedule_rows) != EXPECTED_ROUNDS:
        raise ValueError("Issuer schedule is missing a homepage round")

    events = []
    for tr in home.find_all("tr"):
        cells = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
        if len(cells) != 4:
            continue
        match = TITLE.fullmatch(cells[0])
        if match is None or match["round"] not in EXPECTED_ROUNDS:
            continue
        if match["grade"] != "2":
            raise ValueError("The homepage round is no longer 2급")
        period = MMDD_PERIOD.fullmatch(cells[1])
        if period is None:
            raise ValueError(f"No complete registration period in {match['round']}")
        exam_date, result_date = cells[2], cells[3]
        if not (re.fullmatch(r"2026-12-\d{2}", exam_date)
                and re.fullmatch(r"2026-12-\d{2}", result_date)):
            raise ValueError(f"The homepage does not state full 2026 dates in {match['round']}")
        registration_start = f"2026-{period[1]}-{period[2]}"
        registration_end = f"2026-{period[3]}-{period[4]}"
        for value in (registration_start, registration_end, exam_date, result_date):
            datetime.fromisoformat(value)
        if not (registration_start <= registration_end <= exam_date <= result_date):
            raise ValueError(f"Unexpected date ordering in {match['round']}")
        row = schedule_rows[match["round"]]
        if len(row) != 7 or row[0] != f"카페바리스타2급({match['round']}) ({match['venue']})":
            raise ValueError(f"Issuer schedule identity mismatch in {match['round']}")
        phase_index = 1 if match["phase"] == "필기" else 4
        if row[phase_index:phase_index + 3] != [cells[1], _month_day(exam_date), _month_day(result_date)]:
            raise ValueError(f"Issuer schedule dates mismatch in {match['round']}")
        events.append({
            "round": match["round"],
            "grade": "2급",
            "phase": match["phase"],
            "venue": match["venue"],
            "registration_raw": cells[1],
            "registration_start": registration_start,
            "registration_end": registration_end,
            "exam_date": exam_date,
            "result_date": result_date,
        })
    if {row["round"] for row in events} != EXPECTED_ROUNDS or len(events) != 3:
        raise ValueError("Issuer homepage no longer lists exactly the three reviewed rounds")
    return sorted(events, key=lambda row: (row["exam_date"], row["round"]))


def build_events(rows: list[dict]) -> list[dict]:
    events = []
    for line, row in enumerate(rows, 1):
        event = empty_event(f"{SOURCE_ID}:{row['round']}", SOURCE_ID, line, "카페바리스타", row)
        event.update(
            source_record_id=f"2012-1118:2급:{row['round']}:{row['phase']}",
            source_record_url=HOME_URL,
            qualification_id=QID,
            qualification_type="등록 민간자격",
            exam_title=f"2026년 카페바리스타 2급 제{row['round']}회 {row['phase']} ({row['venue']})",
            exam_kind="등록 민간자격시험",
            round_label=f"제{row['round']}회, {row['venue']}",
            phase="written" if row["phase"] == "필기" else "practical",
            phase_raw=row["phase"],
            schedule_year="2026",
            schedule_year_basis="issuer_homepage_full_exam_and_result_dates",
            registration_start=row["registration_start"],
            registration_end=row["registration_end"],
            exam_date_raw=row["exam_date"],
            exam_start=row["exam_date"],
            exam_end=row["exam_date"],
            exam_location=row["venue"],
            result_date=row["result_date"],
        )
        events.append(event)
    return events


def import_events(connection: sqlite3.Connection, events: list[dict]) -> dict:
    identity = connection.execute(
        "SELECT name,family,managing_body,status,grade,registration_number "
        "FROM qualification WHERE id=?", (QID,),
    ).fetchone()
    expected = ("카페바리스타", "private", ISSUER, "등록완료", "1급,2급", "2012-1118")
    if identity != expected:
        raise ValueError(f"PQI catalog identity changed: {identity}")
    for event in events:
        duplicate = connection.execute(
            "SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=? "
            "AND phase=? AND exam_location=? AND source_id<>? LIMIT 1",
            (QID, event["exam_start"], event["phase"], event["exam_location"], SOURCE_ID),
        ).fetchone()
        if duplicate:
            raise ValueError(f"Another source already records the same sitting: {duplicate[0]}")
    before = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
    replaced = connection.execute("SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,)).fetchone()[0]
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "2026년 12월 카페바리스타 2급 지역별 시험일정",
            "provider": ISSUER,
            "source_url": HOME_URL,
            "raw_path": HOME.relative_to(ROOT).as_posix(),
            "retrieved_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
            "source_modified_at": None,
            "sha256": HASHES[HOME],
            "rows": len(events),
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        for event in events:
            connection.execute(INSERT_EVENT, event)
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("Cafe barista import violates foreign keys")
        after = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
        if after != before - replaced + len(events):
            raise ValueError("Cafe barista event count changed unexpectedly")
    return {"before": before, "after": after, "replaced": replaced}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--import", dest="do_import", action="store_true")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    args = parser.parse_args()
    rows = verify_official_sources()
    events = build_events(rows)
    outcome = None
    if args.do_import:
        with sqlite3.connect(args.database, timeout=60) as connection:
            outcome = import_events(connection, events)
    audit = {
        "checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "qualification_id": QID,
        "registration_number": "2012-1118",
        "qualification_name": "카페바리스타",
        "issuer": ISSUER,
        "pqi_2025_grade_2_acquirers": 1509,
        "scope": "Only three 2급 homepage rows with explicit full 2026 exam and result dates; venue-specific exams",
        "identity_assignment_basis": "The issuer's registry on the same site explicitly lists 2012-1118 카페바리스타(1,2급) 필기.실기 and the site footer brands the (사) association.",
        "identity_limitation": "Individual exam rows omit their registration number. PQI separately lists a same-name (주) corporate qualification 2026-008501 at ncook.org. The site footer and its own registration list support assigning these rows to the (사) association's 2012-1118, but exact per-row registration is not printed; applicants should verify the number before applying.",
        "not_imported": "Other rows on the issuer's detailed schedule omit the year; training course dates are excluded",
        "official_sources": [
            {"url": url, "path": path.relative_to(ROOT).as_posix(), "sha256": HASHES[path]}
            for path, url in ((HOME, HOME_URL), (SCHEDULE, SCHEDULE_URL),
                              (REGISTRATION, REGISTRATION_URL), (PQI, PQI_URL),
                              (PQI_OTHER, PQI_OTHER_URL))
        ],
        "exam_events": rows,
        "future_dates_inferred_from_other_years": False,
        "imported": args.do_import,
        "outcome": outcome,
    }
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"verified": True, "qualification_id": QID,
                      "event_count": len(events), "imported": args.do_import}, ensure_ascii=False))


if __name__ == "__main__":
    main()
