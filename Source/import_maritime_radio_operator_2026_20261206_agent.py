"""Verify official 통신사 holder count and the 2026 on-demand oral exams.

Default mode only audits source snapshots. Pass --import to load the four
published oral-exam rounds into a specified or local SQLite catalogue.
"""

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
RAW = ROOT / "raw"
AUDIT = ROOT / "audit_maritime_radio_operator_2026_20261206_agent.json"
QID = "NP:통신사"
SID = "kimft-maritime-radio-oral-2026-agent"
SCHEDULE_URL = "https://lems.seaman.or.kr/Lems/LAExamSchedule/selectLAExamScheduleView.do"
MOLIT_PAGE_URL = "https://www.molit.go.kr/USR/policyData/dtl.jsp?id=4852"
MOLIT_PDF_URL = (
    "https://www.molit.go.kr/portal/common/download/DownloadMltm2.jsp?"
    "FilePath=portal/DextUpload/202509/20250904_134618_391.pdf&"
    "FileName=%28%EB%B6%99%EC%9E%841%29%202025%EB%85%84%20%EA%B5%90%ED%86%B5%"
    "95%88%EC%A0%84%20%EC%97%B0%EC%B0%A8%EB%B3%B4%EA%B3%A0%EC%84%9C.pdf"
)
SCHEDULE_FILE = "kimft_seaman_schedule_2026_20261206_agent.html"
PDF_FILE = "molit_maritime_license_holders_2024_20261206_agent.pdf"
PDF_PAGE_FILE = "molit_maritime_license_holders_2024_page_513_20261206_agent.txt"
HASHES = {
    SCHEDULE_FILE: "05b1a937852a2f58b177c00fc6afd28bea006e3806785e75214ce9ed65b2731c",
    PDF_FILE: "6b18e49af517ebbdb696b51976d5b29384101bd72c09d98577cad7a85d629eee",
    PDF_PAGE_FILE: "3dd77cb6c7e998b37b8d30d4685245c7e49904040a47a58c69f71377e2267c81",
}
KST = timezone(timedelta(hours=9))
ROUNDS = (
    (1, "2026-01-15", "2026-01-16", "2026-01-24", "2026-01-26", "1.15(목) ~ 1.16(금) 1.24(토) 1.26(월)"),
    (2, "2026-04-09", "2026-04-10", "2026-04-18", "2026-04-20", "4.9(목) ~ 4.10(금) 4.18(토) 4.20(월)"),
    (3, "2026-07-15", "2026-07-17", "2026-07-25", "2026-07-27", "7.15(수) ~ 7.17(금) 7.25(토) 7.27(월)"),
    (4, "2026-10-01", "2026-10-02", "2026-10-10", "2026-10-12", "10.1(목) ~ 10.2(금) 10.10(토) 10.12(월)"),
)


def snapshot(name: str) -> bytes:
    data = (RAW / name).read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    if sha != HASHES[name]:
        raise ValueError(f"Official snapshot changed: {name}: {sha}")
    return data


def normalized(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def validate_sources() -> dict:
    html = snapshot(SCHEDULE_FILE)
    pdf = snapshot(PDF_FILE)
    excerpt = snapshot(PDF_PAGE_FILE).decode("utf-8")
    if not pdf.startswith(b"%PDF"):
        raise ValueError("MOLIT holder-count PDF signature missing")
    holders = normalized(excerpt)
    if (
        "2024년 말 현재 유효한" not in holders
        or "통신사 18,441명" not in holders
        or "운항사 48명" not in holders
    ):
        raise ValueError("Official MOLIT holder count not found on PDF page 513")
    text = normalized(" ".join(BeautifulSoup(html, "html.parser").stripped_strings))
    start = text.find("상시시험(면접)")
    end = text.find("상시시험(필기)", start)
    if start < 0 or end < 0:
        raise ValueError("KIMFT oral-exam section missing")
    section = text[start:end]
    if "통신사 전 등급" not in section or "부산(한국해양수산연수원)" not in section:
        raise ValueError("통신사 is not explicitly in the oral-exam scope")
    if "접수시작일 10:00 ~ 접수마감일 18:00" not in section:
        raise ValueError("Official registration hours missing")
    for round_no, *_dates, row_text in ROUNDS:
        if f"{round_no} {row_text}" not in section:
            raise ValueError(f"KIMFT oral-exam round {round_no} changed")
    return {"holders_as_of": "2024-12-31", "holders": 18441, "pdf_page_one_based": 513}


def build_events() -> list[dict]:
    events = []
    for number, reg_start, reg_end, exam_day, result_day, official_row in ROUNDS:
        title = f"2026년 상시면접 제{number}회 해기사시험"
        event = empty_event(f"{SID}:{number}", SID, number, "통신사", {
            "source_section": "2026년도 해기사시험 연간일정 / 상시시험(면접)",
            "official_row": official_row,
            "scope": "통신사 전 등급, 부산 한국해양수산연수원",
        })
        event.update(
            source_record_id=f"KIMFT-2026-oral-{number}", source_record_url=SCHEDULE_URL,
            qualification_id=QID, qualification_type="국가전문자격",
            exam_title=title, exam_kind="해기사시험", round_label=f"2026년 상시면접 제{number}회",
            phase="practical_or_oral", phase_raw="면접시험", schedule_year="2026",
            schedule_year_basis="official_announcement",
            registration_start=reg_start, registration_end=reg_end,
            online_registration_raw=f"{reg_start} 10:00 ~ {reg_end} 18:00",
            online_registration_start=reg_start, online_registration_end=reg_end,
            exam_date_raw=exam_day, exam_start=exam_day, exam_end=exam_day,
            exam_location="부산 한국해양수산연수원", result_date=result_day,
        )
        events.append(event)
    return events


def import_events(connection: sqlite3.Connection, events: list[dict]) -> dict:
    connection.execute("PRAGMA foreign_keys=ON")
    found = connection.execute(
        "SELECT family,name,managing_body FROM qualification WHERE id=?", (QID,)
    ).fetchone()
    expected = ("national_professional", "통신사", "한국해양수산연수원")
    if found != expected:
        raise ValueError(f"Qualification identity changed: {found}")
    for event in events:
        duplicate = connection.execute(
            "SELECT id FROM exam_event WHERE qualification_id=? AND phase=? AND exam_start=? AND source_id<>?",
            (QID, event["phase"], event["exam_start"], SID),
        ).fetchone()
        if duplicate:
            raise ValueError(f"Another source already owns the exam: {duplicate[0]}")
    old_count = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
    replaced = connection.execute("SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SID,)).fetchone()[0]
    schedule_path = RAW / SCHEDULE_FILE
    source = {
        "id": SID, "title": "2026년도 해기사시험 상시면접 연간일정 (통신사)",
        "provider": "한국해양수산연수원", "source_url": SCHEDULE_URL,
        "raw_path": f"raw/{SCHEDULE_FILE}",
        "retrieved_at_kst": datetime.fromtimestamp(schedule_path.stat().st_mtime, KST).isoformat(timespec="seconds"),
        "source_modified_at": None, "sha256": HASHES[SCHEDULE_FILE], "rows": len(events),
    }
    with connection:
        upsert_source(connection, source)
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SID,))
        connection.executemany(INSERT_EVENT, events)
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("Foreign-key violations")
        new_count = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
        if new_count != old_count - replaced + len(events):
            raise ValueError("Unexpected event count")
    return {"before": old_count, "after": new_count, "replaced": replaced}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    holders = validate_sources()
    events = build_events()
    result = None
    if args.do_import:
        with sqlite3.connect(args.database, timeout=60) as connection:
            result = import_events(connection, events)
    audit = {
        "qualification_id": QID, "imported": args.do_import, "outcome": result,
        "holder_evidence": {
            **holders, "measure": "valid licence holders, not summed annual issuances",
            "source_page": MOLIT_PAGE_URL, "source_pdf": MOLIT_PDF_URL,
            "pdf_sha256": HASHES[PDF_FILE], "extracted_page_sha256": HASHES[PDF_PAGE_FILE],
            "pdf_raw_path": f"raw/{PDF_FILE}", "extracted_page_raw_path": f"raw/{PDF_PAGE_FILE}",
        },
        "schedule_evidence": {
            "source_url": SCHEDULE_URL, "raw_path": f"raw/{SCHEDULE_FILE}",
            "sha256": HASHES[SCHEDULE_FILE], "scope": "2026 상시면접, 부산, 통신사 전 등급",
            "2027_status": "No 2027 annual seaman schedule found on this 2026 page; no future dates inferred.",
        },
        "event_count": len(events),
        "events": [{"round": i, "phase": e["phase"], "registration_start": e["registration_start"],
                    "registration_end": e["registration_end"], "exam_start": e["exam_start"],
                    "result_date": e["result_date"]} for i, e in enumerate(events, 1)],
    }
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"validated": True, "qualification_id": QID,
                      "holders": holders["holders"], "events": len(events),
                      "imported": args.do_import, "outcome": result}, ensure_ascii=False))


if __name__ == "__main__":
    main()
