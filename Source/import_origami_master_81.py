"""Import the official 81st nationally accredited origami master exam.

The issuer's dated notice is retained and pinned. The 2027 82nd round is only
marked as planned on the issuer site, so it must not be added as an exam day.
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
RAW = ROOT / "raw" / "origami_master_81_20261203.html"
AUDIT = ROOT / "audit_origami_master_81_20261203.json"
SOURCE_ID = "origami-master-81-2026"
SOURCE_URL = "https://www.origami.or.kr/kr/qualification/master.php"
RAW_SHA256 = "3e38cd7ac6d332c0fd1e10945c7c8b62e9d213f8d280b7bc7f0c17c49214bf5b"
QUALIFICATION_ID = "P:2008-0652"
KST = timezone(timedelta(hours=9))


def reviewed_dates() -> dict:
    raw = RAW.read_bytes()
    if hashlib.sha256(raw).hexdigest() != RAW_SHA256:
        raise ValueError("Official origami notice changed; review before import")
    page = BeautifulSoup(raw, "html.parser")
    text = page.get_text(" ", strip=True)
    if "제81회 국가공인 민간자격 종이접기 마스터" not in text:
        raise ValueError("Unexpected origami qualification or round")
    block = next((h.parent for h in page.select("h4.sub-tit")
                  if "자격 검정 일정 및 검정료" in h.get_text(" ", strip=True)), None)
    if block is None:
        raise ValueError("Official origami date table missing")
    rows = block.select("tbody tr")
    if len(rows) != 2:
        raise ValueError("Expected written and practical origami stages")
    first = [cell.get_text(" ", strip=True) for cell in rows[0].find_all("td", recursive=False)]
    second = [cell.get_text(" ", strip=True) for cell in rows[1].find_all("td", recursive=False)]
    if (len(first) != 7 or len(second) != 4 or first[2:5] !=
            ["필기시험", "11:00~12:20", "80분"] or second[:3] !=
            ["실기시험", "13:30~16:30", "3시간"]):
        raise ValueError("Origami exam stages changed")
    if not re.fullmatch(r"2026\.\s*11\s*\.02\(월\)\s*~\s*2026\.\s*11\.\s*13\(금\)", first[0]):
        raise ValueError("Origami application dates changed")
    if not re.fullmatch(r"2026\.\s*12\.\s*06\(일\)", first[1]):
        raise ValueError("Origami examination date changed")
    if "2027년 01월 12일 화요일" not in text:
        raise ValueError("Origami result date changed")
    if date(2026, 12, 6).weekday() != 6 or date(2027, 1, 12).weekday() != 1:
        raise ValueError("Origami weekday conflict")
    return {
        "round": "제81회", "registration_start": "2026-11-02",
        "registration_end": "2026-11-13", "exam_date": "2026-12-06",
        "result_date": "2027-01-12",
        "stages": (("written", "필기", "11:00"),
                   ("practical", "실기", "13:30")),
    }


def catalog_identity(connection: sqlite3.Connection) -> dict:
    connection.row_factory = sqlite3.Row
    row = connection.execute(
        "SELECT id,name,family,status,managing_body,registration_number,accredited,grade "
        "FROM qualification WHERE id=?", (QUALIFICATION_ID,),
    ).fetchone()
    if row is None:
        raise ValueError("PQI origami qualification missing")
    identity = dict(row)
    if (identity["name"] != "종이접기" or identity["family"] != "private"
            or identity["status"] != "등록완료"
            or identity["managing_body"] != "(사)한국종이접기협회"
            or identity["registration_number"] != "2008-0652"
            or identity["accredited"] != "부분공인"
            or "마스터" not in (identity["grade"] or "")):
        raise ValueError(f"Origami PQI identity changed: {identity}")
    return identity


def build_events(official: dict, identity: dict) -> list[dict]:
    events = []
    for line, (phase, label, start_time) in enumerate(official["stages"], 1):
        event = empty_event(
            f"{SOURCE_ID}:{phase}", SOURCE_ID, line, identity["name"],
            {"official_round": official["round"], "grade": "마스터",
             "phase": label, "exam_date": official["exam_date"]},
        )
        event.update(
            source_record_id=f"81:{phase}", source_record_url=SOURCE_URL,
            qualification_id=QUALIFICATION_ID, qualification_type="국가공인 민간자격",
            exam_title=f"제81회 종이접기 마스터 {label}",
            exam_kind="정기검정", round_label="제81회 마스터",
            phase=phase, phase_raw=label,
            schedule_year="2026", schedule_year_basis="official_issuer_notice",
            registration_start=official["registration_start"],
            registration_end=official["registration_end"],
            exam_date_raw=official["exam_date"], exam_start=official["exam_date"],
            exam_end=official["exam_date"], exam_start_time=start_time,
            result_date=official["result_date"],
        )
        events.append(event)
    return events


def import_events(connection: sqlite3.Connection, events: list[dict]) -> None:
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID, "title": "제81회 국가공인 종이접기 마스터 자격시험",
            "provider": "(사)한국종이접기협회", "source_url": SOURCE_URL,
            "raw_path": str(RAW.relative_to(ROOT)).replace("\\", "/"),
            "retrieved_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
            "source_modified_at": "2026-10-31", "sha256": RAW_SHA256,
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
    official = reviewed_dates()
    with sqlite3.connect(args.database, timeout=30) as connection:
        identity = catalog_identity(connection)
        events = build_events(official, identity)
        if args.do_import:
            import_events(connection, events)
    args.audit_output.write_text(json.dumps({
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "source_url": SOURCE_URL, "raw_sha256": RAW_SHA256,
        "qualification_id": QUALIFICATION_ID,
        "registration_start": official["registration_start"],
        "registration_end": official["registration_end"],
        "exam_date": official["exam_date"],
        "result_date": official["result_date"],
        "stages": [list(stage) for stage in official["stages"]],
        "not_imported": "2027 제82회는 날짜 미발표",
        "imported": args.do_import,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
