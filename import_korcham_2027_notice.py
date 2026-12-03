"""Import exact 2027 exam dates from the KCCI's 2026-11-25 official notice.

The common first day for local test centers is not a subject-specific booking.
Only the explicitly dated visual-information and accounting examinations become
catalog events. Other year/month statements remain in the audit report.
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
HTML = ROOT / "raw" / "korcham_2027_always_notice.html"
AUDIT = ROOT / "audit_korcham_2027_notice.json"
SOURCE_ID = "korcham-2027-always-notice"
SOURCE_URL = "https://license.korcham.net/customer/noticeview.do?num=267646&pg=1&search=&word="
EXPECTED_SHA256 = "027ece263f2eb021059251eef633407a24db7f919af851f3a495b04f7aa7f466"
VISUAL_ID = "LAW2026:20"
ACCOUNTING_ID = "LAW2026:8"


def official_dates() -> tuple[list[dict], str]:
    raw = HTML.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED_SHA256:
        raise ValueError("KCCI official notice changed; recheck its dates")
    html = BeautifulSoup(raw, "html.parser")
    cells = html.select("td.txt_area_01")
    if len(cells) != 1:
        raise ValueError("KCCI notice content cell is missing or ambiguous")
    notice = cells[0].get_text(" ", strip=True)
    if ("2027년 대한상공회의소 상시 자격시험 시작일정" not in notice
            or "2026년 11월 25일 대한상공회의소 자격평가사업단" not in notice):
        raise ValueError("Unexpected KCCI notice text")

    accounting = re.search(
        r"전산회계운용사 1급 실기\s*-\s*(\d{1,2}월\s*\d{1,2}일),\s*(\d{1,2}월\s*\d{1,2}일)",
        notice,
    )
    visual = re.search(
        r"경영정보시각화능력\s*:\s*연간 총8회\s*-\s*필기\s*:\s*"
        r"1·4·7·10월 지정주 토요일\s*\(([^)]+)\)\s*-\s*실기\s*:\s*"
        r"2·5·8·11월 지정주 토요일\s*\(([^)]+)\)", notice,
    )
    if not accounting or not visual:
        raise ValueError("KCCI subject-specific exact dates not found")

    def normalized(short: str) -> str:
        numbers = re.findall(r"\d+", short)
        if len(numbers) != 2:
            raise ValueError(f"Ambiguous KCCI date: {short}")
        day = date(2027, int(numbers[0]), int(numbers[1]))
        if day.weekday() != 5:
            raise ValueError(f"KCCI notice says Saturday but got {day}")
        return day.isoformat()

    written = [normalized(value) for value in visual[1].split(",")]
    practical = [normalized(value) for value in visual[2].split(",")]
    accounting_days = [normalized(value) for value in accounting.groups()]
    if ([len(written), len(practical), len(accounting_days)] != [4, 4, 2]
            or written != sorted(written) or practical != sorted(practical)
            or accounting_days != sorted(accounting_days)):
        raise ValueError("KCCI date groups have an unexpected number or order")
    rows = []
    for phase, dates in (("written", written), ("practical_or_oral", practical)):
        for index, day in enumerate(dates, start=1):
            rows.append({"qualification_id": VISUAL_ID, "phase": phase,
                         "sequence": index, "exam_date": day})
    for index, day in enumerate(accounting_days, start=1):
        rows.append({"qualification_id": ACCOUNTING_ID,
                     "phase": "practical_or_oral", "sequence": index,
                     "exam_date": day})
    return rows, notice


def build_events(rows: list[dict], connection: sqlite3.Connection) -> list[dict]:
    names = {VISUAL_ID: "경영정보시각화능력", ACCOUNTING_ID: "전산회계운용사1급"}
    events = []
    for source_row, row in enumerate(rows, start=1):
        identifier = row["qualification_id"]
        name = names[identifier]
        identity = connection.execute(
            "SELECT id,name,family,status FROM qualification WHERE id=?", (identifier,),
        ).fetchone()
        if identity != (identifier, name, "national_technical", None):
            raise ValueError(f"Current national technical qualification changed: {identity}")
        phase_name = "필기" if row["phase"] == "written" else "실기"
        event = empty_event(
            f"{SOURCE_ID}:{identifier}:{row['phase']}:{row['sequence']}",
            SOURCE_ID, source_row, name, row,
        )
        event.update(
            source_record_id=f"notice:267646:{identifier}:{row['phase']}:{row['sequence']}",
            source_record_url=SOURCE_URL,
            qualification_id=identifier,
            qualification_type="국가기술자격",
            exam_title=f"2027년 {name} {phase_name} 지정일 시험",
            exam_kind="상시시험 지정일",
            phase=row["phase"],
            phase_raw=phase_name,
            schedule_year="2027",
            schedule_year_basis="official_issuer_announcement",
            exam_date_raw=row["exam_date"],
            exam_start=row["exam_date"],
            exam_end=row["exam_date"],
        )
        events.append(event)
    return events


def apply(connection: sqlite3.Connection, events: list[dict]) -> None:
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "대한상공회의소 2027년 상시 자격시험 시작일정 안내",
            "provider": "대한상공회의소 자격평가사업단",
            "source_url": SOURCE_URL,
            "raw_path": str(HTML.relative_to(ROOT)).replace("\\", "/"),
            "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
            "source_modified_at": "2026-11-25",
            "sha256": EXPECTED_SHA256,
            "rows": len(events),
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, events)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    rows, notice = official_dates()
    with sqlite3.connect(args.database, timeout=30) as connection:
        events = build_events(rows, connection)
        if args.apply:
            apply(connection, events)
    AUDIT.write_text(json.dumps({
        "source_url": SOURCE_URL, "sha256": EXPECTED_SHA256,
        "notice_date": "2026-11-25", "events": rows,
        "not_imported_as_subject_exam": {
            "common_first_registration_day": "2027-01-04",
            "common_first_exam_day": "2027-01-08",
            "reason": "The notice says local centers may differ; it does not assign this day to a specific subject or center.",
            "month_only_qualifications": ["비서1급", "비서2급", "비서3급", "전산회계운용사1급 필기"],
        },
        "notice_text": notice,
        "applied": args.apply,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"applied": args.apply, "events": len(events),
                      "qualifications": len({e['qualification_id'] for e in events})}))


if __name__ == "__main__":
    main()
