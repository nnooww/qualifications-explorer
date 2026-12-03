"""Import issuer-published KAC/KPC/KSC exam periods for 2026 and 2027."""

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
AUDIT = ROOT / "audit_kcoach_coaching_2026_2027.json"
QUALIFICATIONS = (
    ("KAC", "P:2010-0138", "KAC/Korea Associate Coach", "2010-0138"),
    ("KPC", "P:2010-0137", "KPC/Korea Pro-Coach", "2010-0137"),
    ("KSC", "P:2015-005740", "KSC", "2015-005740"),
)
SOURCES = {
    2026: {
        "id": "kcoach-coaching-2026-final",
        "url": "https://www.kcoach.or.kr/cms/FrBoardCon/FrBoardView.do?pageNo=1&pagePerCnt=15&MENU_ID=420&CONTENTS_NO=1&SITE_NO=2&BOARD_SEQ=18&BBS_SEQ=1176",
        "path": ROOT / "raw" / "kcoach_kac_2026_notice.html",
        "sha256": "3e021bfefe53dc8e70254f1920a1fdd5988df2fcc32f10593cd7276fe9588b62",
    },
    2027: {
        "id": "kcoach-coaching-2027",
        "url": "https://www.kcoach.or.kr/cms/FrBoardCon/FrBoardView.do?pageNo=1&pagePerCnt=15&MENU_ID=420&CONTENTS_NO=1&SITE_NO=2&BOARD_SEQ=18&BBS_SEQ=1252",
        "path": ROOT / "raw" / "kcoach_kac_2027_notice.html",
        "sha256": "47aa22da512c69c2d95b963cd5f95e03ddad230ba1d510156a71dee0ec4fc6e2",
    },
}
MD = re.compile(r"(?<!\d)(\d{1,2})[./](\d{1,2})(?!\d)")


def _day(text: str, year: int, *, last: bool = False) -> str:
    matches = MD.findall(text)
    if not matches:
        raise ValueError(f"No official month/day in {text!r}")
    month, day = matches[-1 if last else 0]
    return date(year, int(month), int(day)).isoformat()


def _table(year: int) -> list[list[str]]:
    spec = SOURCES[year]
    raw = spec["path"].read_bytes()
    if hashlib.sha256(raw).hexdigest() != spec["sha256"]:
        raise ValueError(f"Official {year} coaching notice changed; review before importing")
    page = BeautifulSoup(raw, "html.parser")
    tables = []
    for table in page.select("table"):
        text = table.get_text(" ", strip=True)
        if "필기시험" in text and "실기시험" in text:
            tables.append(table)
    if len(tables) != 1:
        raise ValueError(f"Expected one official {year} coaching timetable")
    return [[cell.get_text(" ", strip=True) for cell in tr.find_all(["th", "td"])]
            for tr in tables[0].select("tr")]


def official_rows() -> dict[int, list[dict]]:
    rows_2026 = _table(2026)
    if len(rows_2026) != 10 or not all(len(row) == 7 for row in rows_2026):
        raise ValueError("2026 coaching timetable shape changed")
    if ("실기접수기간" not in rows_2026[7][0]
            or "실기시험" not in rows_2026[8][0]
            or "최종합격자" not in rows_2026[9][0]):
        raise ValueError("2026 coaching timetable labels changed")
    practical_2026 = {
        "round": 6, "phase": "practical",
        "registration_start": _day(rows_2026[7][6], 2026),
        "registration_end": _day(rows_2026[7][6], 2026, last=True),
        "exam_start": _day(rows_2026[8][6], 2026),
        "exam_end": _day(rows_2026[8][6], 2026, last=True),
        "result_date": _day(rows_2026[9][6], 2026),
    }
    if (practical_2026["exam_start"], practical_2026["exam_end"]) != (
            "2026-12-12", "2026-12-13"):
        raise ValueError("2026 final practical period changed")

    original = _table(2027)
    if len(original) != 14 or any(len(row) not in (6, 7) for row in original):
        raise ValueError("2027 coaching timetable shape changed")
    table = [row if len(row) == 7 else [""] + row for row in original]
    labels = {3: "서류접수기간", 5: "필기접수기간", 7: "필기시험", 9: "필기합격자",
              10: "실기접수기간", 12: "실기시험", 13: "최종합격자"}
    if any(label not in table[index][0] for index, label in labels.items()):
        raise ValueError("2027 coaching timetable labels changed")
    future = []
    for round_number in range(1, 7):
        col = round_number
        written = {
            "round": round_number, "phase": "written",
            "registration_start": _day(table[5][col], 2027),
            "registration_end": _day(table[6][col], 2027),
            "exam_start": _day(table[7][col], 2027),
            "exam_end": _day(table[8][col], 2027),
            "result_date": _day(table[9][col], 2027),
        }
        practical = {
            "round": round_number, "phase": "practical",
            "registration_start": _day(table[10][col], 2027),
            "registration_end": _day(table[11][col], 2027),
            "exam_start": _day(table[12][col], 2027),
            "exam_end": _day(table[12][col], 2027, last=True),
            "result_date": _day(table[13][col], 2027),
        }
        for row in (written, practical):
            if not (row["registration_start"] <= row["registration_end"] <
                    row["exam_start"] <= row["exam_end"] < row["result_date"]):
                raise ValueError(f"Unexpected coaching date order: {row}")
            future.append(row)
    if (future[0]["exam_start"], future[-1]["exam_start"]) != (
            "2027-02-01", "2027-12-11"):
        raise ValueError("Reviewed 2027 coaching year endpoints changed")
    return {2026: [practical_2026], 2027: future}


def catalog_identities(connection: sqlite3.Connection) -> dict[str, str]:
    found = {}
    for label, identifier, name, registration in QUALIFICATIONS:
        row = connection.execute(
            "SELECT name,managing_body,status,registration_number,family "
            "FROM qualification WHERE id=?", (identifier,),
        ).fetchone()
        if (not row or row != (name, "(사)한국코치협회", "등록완료", registration, "private")):
            raise ValueError(f"PQI {label} identity changed: {row}")
        found[label] = identifier
    return found


def build_events(year: int, rows: list[dict], identities: dict[str, str]) -> list[dict]:
    spec = SOURCES[year]
    output = []
    for label, identifier, name, registration in QUALIFICATIONS:
        for row in rows:
            raw = {"credential": label, **row}
            phase_label = "필기" if row["phase"] == "written" else "실기"
            source_record_id = f"{year}:{row['round']}:{label}:{row['phase']}"
            event = empty_event(f"{spec['id']}:{source_record_id}", spec["id"],
                                len(output) + 1, name, raw)
            event.update(
                source_record_id=source_record_id, source_record_url=spec["url"],
                qualification_id=identities[label], qualification_type="등록민간자격",
                exam_title=f"{year}년 제{row['round']}차 {label} {phase_label}시험",
                exam_kind="코치인증자격시험",
                round_label=f"{year}년 제{row['round']}차 {label}",
                phase=row["phase"], phase_raw=phase_label,
                schedule_year=str(year), schedule_year_basis="official_issuer_timetable",
                registration_start=row["registration_start"],
                registration_end=row["registration_end"],
                online_registration_raw=f"{row['registration_start']}~{row['registration_end']}",
                online_registration_start=row["registration_start"],
                online_registration_end=row["registration_end"],
                exam_date_raw=f"{row['exam_start']}~{row['exam_end']}",
                exam_start=row["exam_start"], exam_end=row["exam_end"],
                result_date=row["result_date"],
            )
            output.append(event)
    return output


def import_events(connection: sqlite3.Connection, by_year: dict[int, list[dict]]) -> None:
    connection.execute("PRAGMA foreign_keys = ON")
    with connection:
        for year, events in by_year.items():
            spec = SOURCES[year]
            upsert_source(connection, {
                "id": spec["id"], "title": f"{year}년 코치인증자격시험 일정",
                "provider": "(사)한국코치협회", "source_url": spec["url"],
                "raw_path": str(spec["path"].relative_to(ROOT)).replace("\\", "/"),
                "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
                "source_modified_at": None, "sha256": spec["sha256"], "rows": len(events),
            })
            connection.execute("DELETE FROM exam_event WHERE source_id=?", (spec["id"],))
            connection.executemany(INSERT_EVENT, events)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    rows = official_rows()
    with sqlite3.connect(args.database, timeout=30) as connection:
        identities = catalog_identities(connection)
        by_year = {year: build_events(year, records, identities)
                   for year, records in rows.items()}
        if args.do_import:
            import_events(connection, by_year)
    args.audit_output.write_text(json.dumps({
        "sources": {str(year): {"url": spec["url"], "sha256": spec["sha256"]}
                    for year, spec in SOURCES.items()},
        "registration_numbers": [record[3] for record in QUALIFICATIONS],
        "exam_rows": rows,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import,
                      "events": {str(year): len(events) for year, events in by_year.items()}}))


if __name__ == "__main__":
    main()
