"""Validate and optionally import the AIoT Association's 2026-12-13 exams.

The default command only audits archived official evidence. Use ``--import``
on the desired catalog after reviewing the audit; it never invents 2027 dates.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "catalog.sqlite3"
AUDIT = ROOT / "audit_aiot_2026_dec13.json"
KST = timezone(timedelta(hours=9))
BODY = "(사)한국에이아이사물인터넷협회"
SOURCE = {
    "id": "aiot-2026-dec13-official",
    "url": "https://cp.kiot.or.kr/cms/html?CM_CODE=j11gu0",
    "path": ROOT / "raw/aiot_2026_dec13_schedule.html",
    "sha256": "3a036c7b24d10262d69735cad1ddb6f612d72ea2c48f9e707f3346c3c7267269",
}
PQI = {
    "P:2015-002492": {
        "name": "IoT지식능력검정", "pqi_id": "24268", "reported_total": 11282,
        "path": ROOT / "raw/pqi_aiot_2026_iot.html",
        "sha256": "38a5ac94613d1514409d166c05245e5beb4277781f4ecc603e5b2cab60363d1a",
    },
}
EXPECTED_ROWS = (
    ("IoT지식능력검정", "21회", "4.6(월) ~ 5.15(금)", "6.14(일) 10:00", "6.26(금)", "서울, 대전, 부산"),
    ("22회", "10.5(월) ~ 11.13(금)", "12.13(일) 10:00", "12.25(금)", "서울"),
    ("RFID 기술자격검정", "RFID-GL", "39회", "4.6(월) ~ 5.15(금)", "6.14(일) 10:00", "6.26(금)", "서울, 대전, 부산"),
    ("40회", "10.5(월) ~ 11.13(금)", "12.13(일) 10:00", "12.25(금)", "서울"),
    ("RFID-SL", "23회", "10.5(월) ~ 11.13(금)", "12.13(일) 10:00", "12.25(금)", "서울"),
)
EVENT_SPECS = (
    (2, "P:2015-002492", "등급없음", "22회", "iot-22"),
)


def _verified_bytes(path: Path, expected_sha: str) -> bytes:
    raw = path.read_bytes()
    actual = hashlib.sha256(raw).hexdigest()
    if actual != expected_sha:
        raise ValueError(f"Official source SHA-256 changed: {path.name}: {actual}")
    return raw


def read_official_rows() -> list[tuple[str, ...]]:
    soup = BeautifulSoup(_verified_bytes(SOURCE["path"], SOURCE["sha256"]).decode("utf-8"), "html.parser")
    text = soup.get_text(" ", strip=True)
    if "2026년도 시험 일정" not in text or "한국AI사물인터넷" not in text:
        raise ValueError("AIoT issuer or 2026 schedule heading missing")
    tables = soup.find_all("table")
    if len(tables) != 1:
        raise ValueError("Expected one AIoT exam schedule table")
    rows = [
        tuple(cell.get_text(" ", strip=True) for cell in row.find_all(["th", "td"], recursive=False))
        for row in tables[0].find_all("tr")
    ]
    if rows[0] != ("종목", "등급", "회차", "접수기간", "시험일시", "합격자발표", "시행지역"):
        raise ValueError("AIoT table header changed")
    if tuple(rows[1:]) != EXPECTED_ROWS:
        raise ValueError("AIoT official exam rows changed")
    if date(2026, 12, 13).weekday() != 6 or date(2026, 12, 25).weekday() != 4:
        raise ValueError("AIoT weekday/date interpretation inconsistent")
    return rows


def reported_acquisitions() -> dict[str, dict]:
    result = {}
    for qid, evidence in PQI.items():
        soup = BeautifulSoup(_verified_bytes(evidence["path"], evidence["sha256"]).decode("utf-8"), "html.parser")
        text = soup.get_text(" ", strip=True)
        if qid.removeprefix("P:") not in text or evidence["name"] not in text or BODY not in text:
            raise ValueError(f"PQI identity changed: {qid}")
        tables = [table for table in soup.find_all("table") if "검정연도" in table.get_text(" ", strip=True)]
        if len(tables) != 1:
            raise ValueError(f"PQI annual acquisition table absent or ambiguous: {qid}")
        by_year: dict[str, int] = {}
        by_grade: dict[str, int] = {}
        best: tuple[str, str, int] | None = None
        for row in tables[0].find_all("tr")[1:]:
            cells = [cell.get_text(" ", strip=True) for cell in row.find_all(["th", "td"], recursive=False)]
            if len(cells) != 7 or len(cells[0]) != 4 or not cells[0].isdigit():
                raise ValueError(f"PQI acquisition row changed: {qid}")
            count = int(cells[5].replace(",", ""))
            by_year[cells[0]] = by_year.get(cells[0], 0) + count
            by_grade[cells[1]] = by_grade.get(cells[1], 0) + count
            if best is None or count > best[2]:
                best = (cells[0], cells[1], count)
        total = sum(by_year.values())
        if total != evidence["reported_total"] or best is None or best[2] <= 1000:
            raise ValueError(f"PQI single grade-year threshold not verified: {qid}: {best}")
        result[qid] = {"reported_year_totals": by_year, "reported_grade_totals": by_grade,
                       "reported_sum": total,
                       "single_grade_year_over_1000": {"year": best[0], "grade": best[1],
                                                       "acquirers": best[2]}}
    return result


def build_events() -> list[dict]:
    rows = read_official_rows()
    reported_acquisitions()
    events = []
    for row_number, qid, grade, round_name, code in EVENT_SPECS:
        row = rows[row_number]
        name = PQI[qid]["name"]
        event = empty_event(
            f"{SOURCE['id']}:{code}", SOURCE["id"], row_number, name,
            {"official_exam_row": row, "grade": grade, "qualification_anchor": rows[1]},
        )
        event.update(
            source_record_id=f"AIOT-2026-{code}",
            source_record_url=SOURCE["url"],
            qualification_id=qid,
            qualification_type="등록민간자격",
            exam_title=f"2026년 {name} {grade + ' ' if grade != '등급없음' else ''}{round_name} 시험",
            exam_kind="정기검정",
            round_label=f"{round_name}, {grade}" if grade != "등급없음" else round_name,
            phase="unspecified",
            phase_raw="시험",
            schedule_year="2026",
            schedule_year_basis="issuer_2026_exam_schedule",
            registration_start="2026-10-05",
            registration_end="2026-11-13",
            online_registration_raw=row[-4],
            online_registration_start="2026-10-05",
            online_registration_end="2026-11-13",
            exam_date_raw=row[-3],
            exam_start="2026-12-13",
            exam_end="2026-12-13",
            exam_start_time="10:00",
            exam_location="서울",
            result_date="2026-12-25",
        )
        events.append(event)
    return events


def verify_catalog(connection: sqlite3.Connection, events: list[dict]) -> None:
    for event in events:
        identity = connection.execute(
            "SELECT id,name,managing_body,accredited FROM qualification WHERE id=?", (event["qualification_id"],),
        ).fetchone()
        expected = (
            event["qualification_id"], event["qualification_name"], BODY,
            "등록",
        )
        if identity != expected:
            raise ValueError(f"PQI catalog identity changed: {identity}, expected {expected}")
        duplicate = connection.execute(
            """SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=?
               AND round_label=? AND source_id<>?""",
            (event["qualification_id"], event["exam_start"], event["round_label"], SOURCE["id"]),
        ).fetchall()
        if duplicate:
            raise ValueError(f"AIoT exact grade/round already stored under another source: {duplicate}")


def import_events(connection: sqlite3.Connection, events: list[dict]) -> dict:
    if len(events) != 1 or {event["qualification_id"] for event in events} != {"P:2015-002492"}:
        raise ValueError("Only threshold-verified IoT qualification may be imported")
    verify_catalog(connection, events)
    before = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
    old = connection.execute("SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE["id"],)).fetchone()[0]
    with connection:
        upsert_source(connection, {
            "id": SOURCE["id"],
            "title": "한국AI사물인터넷협회 2026년도 시험 일정",
            "provider": BODY,
            "source_url": SOURCE["url"],
            "raw_path": str(SOURCE["path"].relative_to(ROOT)).replace("\\", "/"),
            "retrieved_at_kst": datetime.fromtimestamp(SOURCE["path"].stat().st_mtime, KST).isoformat(timespec="seconds"),
            "source_modified_at": None,
            "sha256": SOURCE["sha256"],
            "rows": len(EXPECTED_ROWS),
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE["id"],))
        connection.executemany(INSERT_EVENT, events)
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("Foreign-key violation after AIoT import")
        after = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
        if after != before - old + len(events):
            raise ValueError("Unexpected AIoT event count change")
    return {"events_before": before, "events_after": after,
            "replaced_source_events": old, "unrelated_events_unchanged": True}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DATABASE)
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    events = build_events()
    acquisitions = reported_acquisitions()
    if args.do_import:
        with sqlite3.connect(args.database, timeout=60) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            outcome = import_events(connection, events)
            existing = outcome["replaced_source_events"]
    else:
        with sqlite3.connect(f"file:{args.database}?mode=ro", uri=True) as connection:
            verify_catalog(connection, events)
            existing = connection.execute(
                "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE["id"],),
            ).fetchone()[0]
        outcome = None
    audit = {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "official_schedule": {
            "url": SOURCE["url"],
            "raw_path": str(SOURCE["path"].relative_to(ROOT)).replace("\\", "/"),
            "sha256": SOURCE["sha256"],
            "year_explicit_in_heading": 2026,
            "change_notice": "공식 페이지는 일정 변경 가능성을 안내하므로 배포 시 재확인 필요",
        },
        "pqi_acquisition_evidence": [
            {
                "qualification_id": qid, "pqi_url": f"https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId={data['pqi_id']}",
                "raw_path": str(data["path"].relative_to(ROOT)).replace("\\", "/"),
                "sha256": data["sha256"],
                **acquisitions[qid],
                "threshold_note": "단일 등급 및 연도 취득자 수 1,000명 초과로 확인",
            }
            for qid, data in PQI.items()
        ],
        "events": [
            {key: event[key] for key in (
                "qualification_id", "qualification_name", "qualification_type", "round_label", "registration_start",
                "registration_end", "exam_start", "exam_start_time", "exam_location", "result_date",
                "source_record_url",
            )} for event in events
        ],
        "database_source_events_before_run": existing,
        "database_writes_this_run": len(events) if args.do_import else 0,
        "imported_this_run": args.do_import,
        "outcome": outcome,
    }
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events), "outcome": outcome}, ensure_ascii=False))


if __name__ == "__main__":
    main()
