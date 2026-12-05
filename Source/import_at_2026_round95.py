"""Audit or import 한국공인회계사회 AT's final 2026 round (제95회)."""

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
DATABASE = ROOT / "catalog.sqlite3"
AUDIT = ROOT / "audit_at_2026_round95.json"
SOURCE_ID = "kicpa-at-2026-round95"
QUALIFICATION_ID = "P:2013-1188"
KST = timezone(timedelta(hours=9))
SOURCES = {
    "plan": {
        "url": "https://at.kicpa.or.kr/home/main_2026.jsp",
        "raw": "raw/kicpa_at_2026_round95_main_20261205.html",
        "sha256": "a9eafbf91486531e2c4ce02c28cbd7beb7ac88d26da8470873910a65a10a984c",
    },
    "detail": {
        "url": "https://at.kicpa.or.kr/home/info/info02001l.jsp",
        "raw": "raw/kicpa_at_2026_round95_calendar_20261205.html",
        "sha256": "a3ac022e66ed83c4ea810e9d5ed3529e93c2aad2bdec437fe9520f43b1c43b78",
    },
    "notice": {
        "url": "https://at.kicpa.or.kr/home/help/help01001v.jsp?bbs_sno=21830&page_count=",
        "raw": "raw/kicpa_at_2026_round95_notice_20261205.html",
        "sha256": "623d8c95c3df33be405f4b81492a877b2afeb88ce3d4ea950a6c897eb74c8c8c",
    },
    "pqi": {
        "url": "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=8589",
        "raw": "raw/kicpa_at_2026_round95_pqi_20261205.html",
        "sha256": "0525a02ee8ba998d6b924a05de7f67a878b85b3235ee85d8f6900680de1ad019",
    },
}
WEEKDAYS = "월화수목금토일"
DATE = re.compile(r"^(\d{1,2})\.(\d{1,2})\s*\(([월화수목금토일])\)$")
RANGE = re.compile(r"^(\d{1,2})\.(\d{1,2})~\s*(\d{1,2})\.(\d{1,2})$")


def checked_bytes(label: str) -> bytes:
    source = SOURCES[label]
    raw = (ROOT / source["raw"]).read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != source["sha256"]:
        raise ValueError(f"Official {label} archive SHA-256 changed: {digest}")
    return raw


def pqi_threshold_evidence() -> dict:
    soup = BeautifulSoup(checked_bytes("pqi"), "html.parser")
    text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))
    if not all(term in text for term in
               ("AT(Accounting Technician)", "한국공인회계사회", "2013-1188")):
        raise ValueError("AT PQI identity changed")
    required = {
        "FAT 2급(공인)": "2025",
        "FAT 1급(공인)": "2025",
        "TAT 2급(공인)": "2025",
        "TAT 1급(공인)": "2021",
    }
    found = {}
    for tr in soup.find_all("tr"):
        row = [cell.get_text(" ", strip=True) for cell in tr.find_all(["td", "th"])]
        if len(row) >= 7 and row[1] in required and row[0] == required[row[1]]:
            if row[1] in found:
                raise ValueError(f"Duplicate PQI acquisition row: {row[1]}")
            acquired = int(row[5].replace(",", ""))
            if acquired <= 1000:
                raise ValueError(f"AT cumulative acquisition threshold not shown: {row[1]}")
            found[row[1]] = {"year": row[0], "acquisitions_in_one_year": acquired}
    if set(found) != set(required):
        raise ValueError("AT PQI grade acquisition rows incomplete")
    return found


def parse_plan() -> dict:
    checked_bytes("detail")
    notice = BeautifulSoup(checked_bytes("notice"), "html.parser")
    if "제95회 AT비대면시험" not in notice.get_text(" ", strip=True):
        raise ValueError("Issuer round-95 notice changed")
    page = BeautifulSoup(checked_bytes("plan"), "html.parser")
    if "2026년 국가공인 AT자격시험일정" not in page.get_text(" ", strip=True):
        raise ValueError("Issuer 2026 AT plan header changed")
    tables = [table for table in page.find_all("table") if "제95회" in table.get_text()]
    if len(tables) != 1:
        raise ValueError("Expected exactly one 2026 AT calendar")
    grid = [[cell.get_text(" ", strip=True) for cell in tr.find_all(["th", "td"])]
            for tr in tables[0].find_all("tr")]
    if len(grid) != 6 or any(len(row) != 9 for row in grid):
        raise ValueError("AT 2026 calendar shape changed")
    if grid[0] != ["구분", *[f"제{number}회" for number in range(88, 96)]]:
        raise ValueError("AT 2026 round headers changed")
    if [row[0] for row in grid[1:]] != ["원서접수", "사전테스트", "시험일자", "합격자발표", "시험등급"]:
        raise ValueError("AT 2026 date field labels changed")
    registration = RANGE.fullmatch(grid[1][-1])
    pretest = RANGE.fullmatch(grid[2][-1])
    exam = DATE.fullmatch(grid[3][-1])
    result = DATE.fullmatch(grid[4][-1])
    if not (registration and pretest and exam and result):
        raise ValueError("AT round-95 dates incomplete")
    def iso(month: str, day: str) -> str:
        return date(2026, int(month), int(day)).isoformat()
    reg_start = iso(registration[1], registration[2])
    reg_end = iso(registration[3], registration[4])
    pretest_start = iso(pretest[1], pretest[2])
    pretest_end = iso(pretest[3], pretest[4])
    exam_day = iso(exam[1], exam[2])
    result_day = iso(result[1], result[2])
    if (WEEKDAYS[date.fromisoformat(exam_day).weekday()] != exam[3]
            or WEEKDAYS[date.fromisoformat(result_day).weekday()] != result[3]):
        raise ValueError("AT round-95 date/weekday mismatch")
    if (reg_start, reg_end, pretest_start, pretest_end, exam_day, result_day) != (
        "2026-12-03", "2026-12-10", "2026-12-16", "2026-12-18",
        "2026-12-19", "2026-12-25",
    ):
        raise ValueError("AT round-95 official plan date changed")
    if grid[5][-1] != "FAT 1,2급 TAT 1,2급":
        raise ValueError("AT round-95 grade coverage changed")
    return {"round": 95, "registration_start": reg_start,
            "registration_end": reg_end, "pretest_start": pretest_start,
            "pretest_end": pretest_end, "exam_start": exam_day,
            "result_date": result_day, "grades": grid[5][-1]}


def build_events() -> tuple[list[dict], dict]:
    evidence = pqi_threshold_evidence()
    row = parse_plan()
    event = empty_event(f"{SOURCE_ID}:95", SOURCE_ID, 1,
                        "AT(Accounting Technician)", row)
    event.update(
        source_record_id="round:95", source_record_url=SOURCES["plan"]["url"],
        qualification_id=QUALIFICATION_ID, qualification_type="공인민간자격",
        exam_title="2026년 제95회 AT자격시험 (FAT 1,2급, TAT 1,2급)",
        exam_kind="정기시험", round_label="제95회", phase="unspecified",
        phase_raw="시험", schedule_year="2026",
        schedule_year_basis="official_issuer_calendar",
        registration_start=row["registration_start"],
        registration_end=row["registration_end"],
        online_registration_start=row["registration_start"],
        online_registration_end=row["registration_end"],
        exam_date_raw="12.19(토)", exam_start=row["exam_start"],
        exam_end=row["exam_start"], result_date=row["result_date"],
    )
    return [event], evidence


def verify_catalog(connection: sqlite3.Connection, events: list[dict]) -> None:
    row = connection.execute(
        "SELECT family,name,managing_body,status,registration_number,accredited "
        "FROM qualification WHERE id=?", (QUALIFICATION_ID,),
    ).fetchone()
    expected = ("private", "AT(Accounting Technician)", "한국공인회계사회",
                "등록완료", "2013-1188", "공인")
    if row != expected:
        raise ValueError(f"AT catalog identity changed: {row}")
    for event in events:
        duplicate = connection.execute(
            "SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=? "
            "AND round_label=? AND source_id<>?",
            (QUALIFICATION_ID, event["exam_start"], event["round_label"], SOURCE_ID),
        ).fetchone()
        if duplicate:
            raise ValueError(f"AT round already recorded by another source: {duplicate[0]}")


def import_events(connection: sqlite3.Connection, events: list[dict]) -> dict:
    verify_catalog(connection, events)
    before = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
    old = connection.execute("SELECT COUNT(*) FROM exam_event WHERE source_id=?",
                             (SOURCE_ID,)).fetchone()[0]
    source = SOURCES["plan"]
    raw_path = ROOT / source["raw"]
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID, "title": "2026년 국가공인 AT자격시험 제95회",
            "provider": "한국공인회계사회", "source_url": source["url"],
            "raw_path": source["raw"],
            "retrieved_at_kst": datetime.fromtimestamp(raw_path.stat().st_mtime, KST).isoformat(timespec="seconds"),
            "source_modified_at": None, "sha256": source["sha256"], "rows": len(events),
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, events)
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("AT round-95 import foreign-key violation")
        after = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
        if after != before - old + len(events):
            raise ValueError("AT round-95 import count changed")
    return {"events_before": before, "events_after": after,
            "replaced_source_events": old}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DATABASE)
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    events, evidence = build_events()
    if args.do_import:
        with sqlite3.connect(args.database, timeout=60) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            outcome = import_events(connection, events)
    else:
        with sqlite3.connect(f"file:{args.database}?mode=ro", uri=True) as connection:
            verify_catalog(connection, events)
        outcome = None
    audit = {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "official_sources": SOURCES,
        "pqi_cumulative_threshold_evidence": evidence,
        "event": {key: events[0][key] for key in (
            "id", "qualification_id", "round_label", "registration_start",
            "registration_end", "exam_start", "result_date", "source_record_url",
        )},
        "pretest": {key: parse_plan()[key] for key in ("pretest_start", "pretest_end")},
        "existing_2027_source_not_modified": "kicpa-at-2027",
        "import_applied": args.do_import, "import_outcome": outcome,
    }
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n",
                                 encoding="utf-8")
    print(json.dumps({"events": len(events), "import_applied": args.do_import,
                      "outcome": outcome}, ensure_ascii=False))


if __name__ == "__main__":
    main()
