"""Import exact local 1/2/3-grade fire safety exam slots published by KFSI.

This is a dated snapshot of the public exam-application grid, not a standing
reservation guarantee. The official site warns that branches can add/cancel
dates and seats can fill; future runs need a new snapshot and review.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from collections import Counter
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
AUDIT = ROOT / "audit_kfsi_fire_safety_late_2026.json"
QID = "NP:소방안전관리자"
SOURCE_ID = "kfsi-fire-safety-slots-20261125"
HOMEPAGE = "https://safe.kfsi.or.kr/exam/ExamApplyList.do"
SOURCES = {
    "21": ("1급", "249858188ab7200c4ea06e6a5d6a1ae5aefb13b0e9df87948312197a1655aa57"),
    "22": ("2급", "58fbd635ba3dd252019235ebf5436a2f01dedd2359316ba4cdaf41046a4bd022"),
    "23": ("3급", "5593c3747c96fcd4d30659e2c36129ead99257ce0475ddeeee6a9a0da9aa6be7"),
}
WEEKDAY = "월화수목금토일"


def grid_url(code: str) -> str:
    return ("https://safe.kfsi.or.kr/exam/ExamApplyGridList.do?tcd=" + code
            + "&viewName=common/schdule/gridBody/examGridBody")


def published_rows() -> list[dict]:
    rows = []
    for code, (grade, expected_sha) in SOURCES.items():
        path = ROOT / "raw" / f"kfsi_fire_safety_{code}_20261125.html"
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != expected_sha:
            raise ValueError(f"KFSI grade {grade} snapshot changed")
        soup = BeautifulSoup(raw, "html.parser")
        all_rows = soup.select("tr.visible-tr")
        if len(all_rows) < 15:
            raise ValueError(f"KFSI grade {grade} grid too short")
        for tr in all_rows:
            cells = tr.select("td")
            if len(cells) != 4:
                raise ValueError("Unexpected KFSI grid columns")
            if "계획없음" in cells[0].get_text():
                continue
            first = " ".join(cells[0].stripped_strings)
            match = re.search(r"(\d{1,2})\.(\d{1,2})\s*\(([월화수목금토일])\)\s*(\d{2}:\d{2})", first)
            if not match:
                raise ValueError(f"Unrecognized KFSI date: {first[:80]}")
            month, day, weekday, time = match.groups()
            scheduled = date(2026, int(month), int(day))
            if WEEKDAY[scheduled.weekday()] != weekday or scheduled < date(2026, 11, 25):
                raise ValueError(f"KFSI date/weekday mismatch: {first[:80]}")
            following = tr.find_next_sibling("tr")
            if following is None or "collspse-tr" not in following.get("class", []):
                raise ValueError("KFSI examination details missing")
            apply_button = following.find("button", onclick=re.compile(r"fnCmdExamInfo"))
            if apply_button is None:
                raise ValueError("KFSI examination identifier missing")
            args = re.search(r"fnCmdExamInfo\('(\d+)',\s*'([0-9])',\s*'([0-9])',\s*'(\d{8})'\)", apply_button["onclick"])
            if not args or args.group(4) != scheduled.strftime("%Y%m%d"):
                raise ValueError("KFSI examination identifier/date mismatch")
            detail = " ".join(following.stripped_strings)
            loc_match = re.search(r"시험장소\s*:\s*(.*?)\s*지도", detail)
            reg_match = re.search(r"접수일정\s*:\s*(\d{1,2})\.(\d{1,2})\s*\(([월화수목금토일])\)\s*(\d{2}:\d{2})", detail)
            registration = None
            if reg_match:
                rm, rd, rw, rt = reg_match.groups()
                registration = date(2026, int(rm), int(rd))
                if WEEKDAY[registration.weekday()] != rw:
                    raise ValueError("KFSI registration weekday mismatch")
            status = cells[3].get_text(" ", strip=True)
            if status not in ("접수가능", "마감", "접수예정"):
                raise ValueError(f"Unexpected KFSI status: {status}")
            rows.append({
                "code": code, "grade": grade, "test_tord_sn": args.group(1),
                "date": scheduled.isoformat(), "time": time,
                "branch": cells[1].get_text(" ", strip=True),
                "site_short": cells[2].get_text(" ", strip=True),
                "site_full": loc_match.group(1).strip() if loc_match else None,
                "registration_opens": registration.isoformat() if registration else None,
                "registration_time": reg_match.group(4) if reg_match else None,
                "status_at_snapshot": status,
            })
    if len({(row["grade"], row["test_tord_sn"]) for row in rows}) != len(rows):
        raise ValueError("Duplicate KFSI exam identifier")
    if len(rows) < 70:
        raise ValueError("KFSI three-grade extraction unexpectedly incomplete")
    return sorted(rows, key=lambda r: (r["date"], r["time"], r["grade"], r["test_tord_sn"]))


def make_events(rows: list[dict]) -> list[dict]:
    events = []
    for line_number, row in enumerate(rows, 1):
        event = empty_event(
            f"{SOURCE_ID}:{row['grade']}:{row['test_tord_sn']}", SOURCE_ID,
            line_number, "소방안전관리자",
            {"grid_url": grid_url(row["code"]), "snapshot_date_kst": "2026-11-25",
             "snapshot_sha256": SOURCES[row["code"]][1], **row},
        )
        event.update(
            source_record_id=f"KFSI:fire-safety:{row['grade']}:{row['test_tord_sn']}",
            source_record_url=HOMEPAGE,
            qualification_id=QID, qualification_type="국가전문자격",
            exam_title=f"2026년 {row['grade']} 소방안전관리자 자격시험",
            exam_kind="소방안전관리자 자격시험",
            round_label=f"{row['grade']}, {row['branch']} {row['site_short']}",
            phase="written", phase_raw="자격시험",
            schedule_year="2026", schedule_year_basis="official_live_application_grid_snapshot",
            registration_start=row["registration_opens"],
            online_registration_start=row["registration_opens"],
            online_registration_raw=(f"{row['registration_opens']} {row['registration_time']}부터 선착순"
                                     if row["registration_opens"] else None),
            exam_date_raw=f"{row['date']} {row['time']} ({row['grade']}, {row['branch']} {row['site_short']})",
            exam_start=row["date"], exam_end=row["date"], exam_start_time=row["time"],
            exam_location=row["site_full"] or f"{row['branch']} {row['site_short']}",
        )
        events.append(event)
    return events


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    rows = published_rows()
    events = make_events(rows)
    report = {
        "source_id": SOURCE_ID, "homepage": HOMEPAGE,
        "snapshot_date_kst": "2026-11-25",
        "source_files_sha256": {grade: sha for _, (grade, sha) in SOURCES.items()},
        "qualification_id": QID, "exam_count": len(events),
        "by_grade": dict(Counter(row["grade"] for row in rows)),
        "by_status_at_snapshot": dict(Counter(row["status_at_snapshot"] for row in rows)),
        "first_exam": rows[0]["date"], "last_exam": rows[-1]["date"],
        "caveat": "This public application grid was captured on November 25. KFSI explicitly warns that regional dates may be added/cancelled and seats may fill; registration status is only a snapshot. The December 4 notice for January 2027 lists announcement/registration timing, not exact individual exam dates, so January days were not guessed.",
        "events": rows,
        "applied": args.apply,
    }
    if args.apply:
        with sqlite3.connect(DB, timeout=30) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            if connection.execute("SELECT id,name,family FROM qualification WHERE id=?", (QID,)).fetchone() != (QID, "소방안전관리자", "national_professional"):
                raise ValueError("KFSI qualification identity mismatch")
            with connection:
                for code, (grade, sha) in SOURCES.items():
                    source_key = f"{SOURCE_ID}:{code}"
                    upsert_source(connection, {
                        "id": source_key, "title": f"소방안전24 {grade} 소방안전관리자 시험신청 공개 일정",
                        "provider": "한국소방안전원", "source_url": grid_url(code),
                        "raw_path": f"raw/kfsi_fire_safety_{code}_20261125.html",
                        "retrieved_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
                        "source_modified_at": None, "sha256": sha,
                        "rows": sum(row["code"] == code for row in rows),
                    })
                # Each event must reference its own grade's source_dataset row.
                for event, row in zip(events, rows):
                    event["source_id"] = f"{SOURCE_ID}:{row['code']}"
                for code in SOURCES:
                    connection.execute("DELETE FROM exam_event WHERE source_id=?", (f"{SOURCE_ID}:{code}",))
                connection.executemany(INSERT_EVENT, events)
    AUDIT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: report[key] for key in ("exam_count", "by_grade", "by_status_at_snapshot", "first_exam", "last_exam", "applied")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
