"""Import exact December 2026 sea-officer CBT dates from the official calendar.

The annual table has a round-specific POST popup. Its listed grades, rather
than the generic annual description, determine which catalog entries receive
each date. The exchange exams (상선교류/어선교류) are not mapped to 운항사.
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
DB = ROOT / "catalog.sqlite3"
SNAPSHOT = ROOT / "raw" / "seaman_2026_dec_rounds.json"
AUDIT = ROOT / "audit_seaman_dec_2026.json"
SOURCE_ID = "seaman-2026-dec-cbt"
CALENDAR_URL = "https://lems.seaman.or.kr/Lems/LAExamSchedule/selectLAExamScheduleView.do"
SNAPSHOT_SHA256 = "bff4dd49736129ad8f488be1e0c789120b2dfbfaf4d94f380eeb1acd487bc8d0"

ROUNDS = {
    22: {"date": "2026-12-02", "date_raw": "12.2(수)",
         "grades": {"항해사": ["1급항해사(상선)", "2급항해사(상선)",
                            "1급항해사(어선)", "2급항해사(어선)"],
                    "기관사": ["1급기관사", "2급기관사"]},
         "scope": {"항해사": "1급, 2급 (상선/어선)", "기관사": "1급, 2급"}},
    23: {"date": "2026-12-03", "date_raw": "12.3(목)",
         "grades": {"항해사": ["3급항해사(상선)", "5급항해사(상선)",
                            "3급항해사(어선)", "5급항해사(어선)",
                            "5급항해사(국내한정 상선)", "5급항해사(국내한정 어선)"],
                    "기관사": ["3급기관사", "5급기관사", "5급기관사(국내한정)"]},
         "scope": {"항해사": "3급, 5급 (상선/어선, 5급 국내한정 포함)",
                   "기관사": "3급, 5급 (5급 국내한정 포함)"}},
    24: {"date": "2026-12-04", "date_raw": "12.4(금)",
         "grades": {"항해사": ["4급항해사(상선)", "6급항해사(상선)",
                            "4급항해사(어선)", "6급항해사(어선)"],
                    "기관사": ["4급기관사", "6급기관사"],
                    "소형선박조종사": ["소형선박조종사"]},
         "scope": {"항해사": "4급, 6급 (상선/어선)", "기관사": "4급, 6급",
                   "소형선박조종사": "단일종목"}},
}


def verified_rounds() -> tuple[dict, list[dict]]:
    digest = hashlib.sha256(SNAPSHOT.read_bytes()).hexdigest()
    if digest != SNAPSHOT_SHA256:
        raise ValueError("Official sea-officer snapshot changed")
    snapshot = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    if snapshot["calendar_url"] != CALENDAR_URL:
        raise ValueError("Unexpected calendar source URL")
    annual = BeautifulSoup(snapshot["calendar_html"], "html.parser")
    annual_text = annual.get_text(" ", strip=True)
    if "2026년도 해기사시험 연간일정" not in annual_text or "상시시험(필기)" not in annual_text:
        raise ValueError("Not the official 2026 sea-officer calendar")
    parsed = []
    for number, expected in ROUNDS.items():
        pattern = re.compile(rf"fnLAExamSchedulePop\('1','2026','3','{number}'\)")
        link = annual.find("a", onclick=pattern)
        if link is None:
            raise ValueError(f"Round {number} absent from annual table")
        cells = [cell.get_text(" ", strip=True) for cell in link.find_parent("tr").find_all("td", recursive=False)]
        if len(cells) < 4 or cells[:4] != [str(number), "11.24(화)", expected["date_raw"], expected["date_raw"]]:
            raise ValueError(f"Official round {number} dates changed: {cells}")
        popup = snapshot["popups"][str(number)]
        if popup["post_data"] != {"examGroup": "1", "examYear": "2026", "examDvn": "3", "examNo": str(number)}:
            raise ValueError(f"Popup {number} identity changed")
        popup_text = BeautifulSoup(popup["html"], "html.parser").get_text(" ", strip=True)
        compact = re.sub(r"\s+", "", popup_text)
        if f"2026년상시필기시험{number}회" not in compact:
            raise ValueError(f"Popup {number} is not the matching round")
        if not all(place in popup_text for place in ("부산", "목포", "인천")):
            raise ValueError(f"Popup {number} locations changed")
        for name, grades in expected["grades"].items():
            for grade in grades:
                if re.sub(r"\s+", "", grade) not in compact:
                    raise ValueError(f"Round {number} no longer offers {grade}")
            parsed.append({
                "round": number, "qualification_name": name,
                "grade_evidence": grades, "exam_date": expected["date"],
                "grade_scope": expected["scope"][name],
                "registration_date": "2026-11-24", "result_date": expected["date"],
                "locations": ["부산", "목포", "인천"],
            })
    return snapshot, parsed


def make_events(rows: list[dict]) -> list[dict]:
    result = []
    for index, row in enumerate(rows, 1):
        name, number = row["qualification_name"], row["round"]
        event = empty_event(f"{SOURCE_ID}:{number}:{name}", SOURCE_ID, index, name,
                            {"calendar_url": CALENDAR_URL, "snapshot_sha256": SNAPSHOT_SHA256, **row})
        event.update(
            source_record_id=f"seaman:2026:cbt:{number}:{name}",
            source_record_url=CALENDAR_URL,
            qualification_id=f"NP:{name}", qualification_type="국가전문자격",
            exam_title=f"2026년 해기사 상시필기시험 제{number}회: {name} {row['grade_scope']}",
            exam_kind="해기사 국가자격시험", round_label=f"상시필기 제{number}회, {row['grade_scope']}",
            phase="written", phase_raw="상시필기시험(CBT)",
            schedule_year="2026", schedule_year_basis="official_annual_calendar_and_round_popup",
            registration_start=row["registration_date"], registration_end=row["registration_date"],
            online_registration_raw="2026.11.24(화) 10:00~18:00 (정원 마감 시 조기 종료)",
            online_registration_start=row["registration_date"],
            online_registration_end=row["registration_date"],
            exam_date_raw=f"2026.{row['exam_date'][5:].replace('-', '.')} ({number}회)",
            exam_start=row["exam_date"], exam_end=row["exam_date"],
            exam_location="부산, 목포, 인천", result_date=row["result_date"],
        )
        result.append(event)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    snapshot, rows = verified_rounds()
    events = make_events(rows)
    report = {
        "source_id": SOURCE_ID, "status": "published_and_imported" if args.apply else "verified_not_applied",
        "official_calendar_url": CALENDAR_URL,
        "raw_snapshot": str(SNAPSHOT.relative_to(ROOT)).replace("\\", "/"),
        "raw_snapshot_sha256": SNAPSHOT_SHA256,
        "collected_at_kst": snapshot["collected_at_kst"],
        "event_count": len(events), "covered_qualification_names": sorted({row["qualification_name"] for row in rows}),
        "events": [{key: event[key] for key in
                    ("id", "qualification_id", "round_label", "registration_start", "exam_start", "result_date")}
                   for event in events],
        "grade_evidence_by_round": {str(number): ROUNDS[number]["grades"] for number in ROUNDS},
        "unmapped": "상선교류/어선교류 시험은 운항사와 같은 자격으로 입증되지 않아 연결하지 않음.",
        "caveat": "Official site says round dates may change. CBT seats are limited, so application may close before the listed 18:00 deadline.",
    }
    if args.apply:
        with sqlite3.connect(DB, timeout=30) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            for name in sorted({row["qualification_name"] for row in rows}):
                if connection.execute(
                    "SELECT id,name,family FROM qualification WHERE id=?", (f"NP:{name}",)
                ).fetchone() != (f"NP:{name}", name, "national_professional"):
                    raise ValueError(f"Catalog identity changed: {name}")
            for event in events:
                if connection.execute(
                    "SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=? "
                    "AND phase=? AND source_id<>? LIMIT 1",
                    (event["qualification_id"], event["exam_start"], "written", SOURCE_ID),
                ).fetchone():
                    raise ValueError(f"Another source already supplies {event['id']}")
            with connection:
                upsert_source(connection, {
                    "id": SOURCE_ID, "title": "2026년도 해기사시험 연간일정 및 제22~24회 상시필기 대상급수",
                    "provider": "한국해양수산연수원", "source_url": CALENDAR_URL,
                    "raw_path": str(SNAPSHOT.relative_to(ROOT)).replace("\\", "/"),
                    "retrieved_at_kst": snapshot["collected_at_kst"],
                    "source_modified_at": None, "sha256": SNAPSHOT_SHA256, "rows": len(events),
                })
                connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
                connection.executemany(INSERT_EVENT, events)
    AUDIT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
