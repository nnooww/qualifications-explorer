"""Import still-future aviation exam days from TS's 2026 credential HWP tables.

The issuer published a distinct file for each credential group. HWP originals
and their locally rendered HTML tables are SHA-pinned. Only exact dates after
2026-11-25 are imported. A published calendar day is not a seat reservation.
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
AUDIT = ROOT / "audit_kotsa_air_dec_2026.json"
NOTICE = "https://lic.kotsa.or.kr/tsportal/board/view.do?board_idx=1449&manage_idx=10&menu_idx=9&viewPage=1"
SOURCE_ROOT = "https://lic.kotsa.or.kr/board/boardFile/download/10/1449/"
DATE_CUTOFF = date(2026, 11, 25)
WEEKDAYS = "월화수목금토일"

FILES = {
    "calendar": (4208, "5502ca258aa88a64f60ff42f32a4e734e33a454ebe098277e0cb5cc1f2364f45", "545c4721d214fc6b49d624154880727583af417ecff4e62ac879aaea3507033e"),
    "light_aircraft": (4209, "86307ab02cfa3489012d3e30f83493012746c68b5d72f05c839582dd855e4442", "3c9cf8804a2e5d03b60290893ab9b06c6b02f7bc9625d52fa08b265d6af4ff29"),
    "maintenance": (4210, "a6139b19a5e81b5900a584811747f3876ed163142d6a5b660d91a83fec8bb5c7", "baf36c74d4012e9b48689078b537b85fb6959bd195c3d3b32c3d1a793edf3a40"),
    "air_traffic": (4211, "1b1ac11ade168ba288010173c0e4dae5d99b201f9b9c375ffe5ee01603ddc945", "5d30c7cf2547223e7dd2977141fddd18daa921d90690cc89d1e889616733d1ff"),
    "flight_dispatch": (4212, "6c6123acce6b35e3278c073e8d5f18bddfce4827c8f793bdba75fcfd93cc6a89", "d5fe4bb9aa0f9efe35152a32fff432af6c2e2f38eb3268b6b90daf48b0ca7b7f"),
}

MAIN_SITE = "서울/부산/광주/대전 항공전용 학과시험장 (지역별 예약 확인)"
FREIGHT_SITE = "춘천/대구/제주 화물시험장 (지역별 예약 확인)"


def source_id(slug: str) -> str:
    return f"kotsa-air-2026-{slug}"


def official_file(slug: str) -> str:
    return SOURCE_ROOT + str(FILES[slug][0]) + ".do"


def read_tables(slug: str) -> list:
    _, hwp_sha, html_sha = FILES[slug]
    hwp = ROOT / "raw" / f"kotsa_air_2026_{slug}.hwp"
    html = ROOT / "raw" / f"kotsa_air_2026_{slug}.html"
    if hashlib.sha256(hwp.read_bytes()).hexdigest() != hwp_sha:
        raise ValueError(f"Official TS HWP changed: {slug}")
    if hashlib.sha256(html.read_bytes()).hexdigest() != html_sha:
        raise ValueError(f"Rendered TS table changed: {slug}")
    tables = BeautifulSoup(html.read_bytes(), "html.parser").select("table")
    if len(tables) < 5 or "2026" not in tables[0].get_text():
        raise ValueError(f"TS HWP table structure changed: {slug}")
    return tables


def month_row(tables: list, table_number: int, month: int) -> list[str]:
    found = []
    for tr in tables[table_number].select("tr"):
        cells = [cell.get_text(" ", strip=True) for cell in tr.find_all(["th", "td"], recursive=False)]
        if cells and cells[0] == f"{month}월":
            found.append(cells)
    if len(found) != 1:
        raise ValueError(f"TS month {month} in table {table_number}: {len(found)} rows")
    return found[0]


def extract_days(month: int, cell: str) -> list[date]:
    matches = re.findall(r"(\d{1,2})일(?:\(([월화수목금토일])\))?", cell)
    if not matches:
        raise ValueError(f"No exact exam date in TS cell: {cell!r}")
    days = []
    for number, weekday in matches:
        d = date(2026, month, int(number))
        if weekday and WEEKDAYS[d.weekday()] != weekday:
            raise ValueError(f"TS HWP weekday mismatch: {d} {weekday}")
        if d > DATE_CUTOFF:
            days.append(d)
    if len(days) != len(set(days)):
        raise ValueError(f"Duplicate day in TS cell: {cell!r}")
    return days


def registration(row: list[str], month: int, table_number: int, phase_raw: str) -> tuple[str | None, str | None]:
    if table_number == 2 or (table_number == 3 and phase_raw == "전문관제 학과시험"):
        return None, None
    raw = row[1]
    if month == 12 and "실비행형" in phase_raw:
        if "11월25일 11:00" not in raw or "27일 23:59" not in raw:
            raise ValueError(f"TS December flight registration changed: {raw}")
        return "2026-11-25", "2026-11-27"
    m = re.search(r"2026년\s*(\d{2})월\s*(\d{2})일\s*(\d{2}:\d{2})", raw)
    if not m:
        raise ValueError(f"TS practical registration start missing: {raw}")
    return date(2026, int(m.group(1)), int(m.group(2))).isoformat(), None


def build_events(slug: str, names: list[str], table_spec: list[tuple]) -> list[dict]:
    tables = read_tables(slug)
    result = []
    source = source_id(slug)
    for table_number, column, phase, phase_raw, variant, location, months in table_spec:
        for month in months:
            row = month_row(tables, table_number, month)
            if column >= len(row):
                raise ValueError(f"TS column {column} absent in {slug} table {table_number}")
            dates = extract_days(month, row[column])
            reg_start, reg_end = registration(row, month, table_number, phase_raw)
            for name in names:
                for exam in dates:
                    uid = f"{name}:{phase}:{phase_raw}:{variant}:{location or 'issuer-site'}:{exam.isoformat()}"
                    item = empty_event(
                        f"{source}:{uid}", source, len(result) + 1, name,
                        {"official_file": official_file(slug), "hwp_sha256": FILES[slug][1],
                         "table_number": table_number, "table_month_row": row,
                         "column": column, "credential": name, "variant": variant,
                         "notice": "연간 계획은 변경될 수 있고 접수 가능 좌석은 예약 화면에서 확인"},
                    )
                    item.update(
                        source_record_id=f"TS-AIR:2026:{slug}:{uid}",
                        source_record_url=official_file(slug),
                        qualification_id=f"NP:{name}", qualification_type="국가전문자격",
                        exam_title=f"2026년 {name} {phase_raw}" + (f" {variant}" if variant else ""),
                        exam_kind="항공분야 자격증명시험",
                        round_label=f"2026년 {month}월",
                        phase=phase, phase_raw=phase_raw,
                        schedule_year="2026", schedule_year_basis="official_annual_credential_calendar",
                        registration_start=reg_start, registration_end=reg_end,
                        exam_date_raw=f"{month}월 {exam.day}일 ({variant or phase_raw}; {row[column]})",
                        exam_start=exam.isoformat(), exam_end=exam.isoformat(),
                        exam_location=location,
                    )
                    result.append(item)
    if len({event["id"] for event in result}) != len(result):
        raise ValueError(f"Duplicate TS event IDs in {slug}")
    return result


def all_events() -> dict[str, list[dict]]:
    written = [
        (2, 1, "written", "학과시험", "항공전용 주중", MAIN_SITE, (11, 12)),
        (2, 2, "written", "학과시험", "항공전용 주말", MAIN_SITE, (12,)),
        (2, 3, "written", "학과시험", "화물시험장 주중", FREIGHT_SITE, (12,)),
    ]
    pilot = written + [
        (6, 2, "practical", "구술면접형 실기", "비행기", None, (12,)),
        (6, 3, "practical", "구술면접형 실기", "헬리콥터", None, (11, 12)),
        (7, 2, "practical", "실비행형 실기", "실비행형", None, (12,)),
    ]
    light = written + [(4, 2, "practical", "실비행형 실기", "실비행형", None, (12,))]
    maintenance = written + [
        (3, col, "practical", "구술면접형 실기", variant, None, months)
        for col, variant, months in ((2, "비행기", (12,)), (3, "헬리콥터", (12,)),
                                     (4, "전자전기계기", (11, 12)))
    ] + [
        (4, col, "practical", "실작업형 실기", variant, None, months)
        for col, variant, months in ((2, "비행기", (11, 12)), (3, "헬리콥터", (12,)),
                                     (4, "전자전기계기", (11, 12)))
    ]
    traffic = written + [(6, 2, "practical", "구술면접형 실기", "관제", None, (12,))]
    professional_traffic = [
        (3, 1, "written", "전문관제 학과시험", "항공전용 학과시험장", MAIN_SITE, (12,)),
        (3, 2, "written", "전문관제 학과시험", "화물시험장", FREIGHT_SITE, (12,)),
        (7, 2, "practical", "실관제형 실기", "실관제형", None, (11, 12)),
    ]
    dispatch = written + [(5, 2, "practical", "실작업형 실기", "운항관리", None, (12,))]
    return {
        "calendar": build_events("calendar", ["운송용조종사", "사업용조종사", "자가용조종사"], pilot),
        "light_aircraft": build_events("light_aircraft", ["경량항공기조종사"], light),
        "maintenance": build_events("maintenance", ["항공정비사"], maintenance),
        "air_traffic": (
            build_events("air_traffic", ["항공교통관제사"], traffic)
            + build_events("air_traffic", ["전문항공교통관제사"], professional_traffic)
        ),
        "flight_dispatch": build_events("flight_dispatch", ["운항관리사"], dispatch),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    groups = all_events()
    by_credential = Counter(event["qualification_id"] for events in groups.values() for event in events)
    report = {
        "official_notice": NOTICE,
        "notice_published_on": "2025-12-04",
        "date_cutoff_exclusive": DATE_CUTOFF.isoformat(),
        "source_files": {slug: {"url": official_file(slug), "hwp_path": f"raw/kotsa_air_2026_{slug}.hwp",
                                "hwp_sha256": FILES[slug][1], "rendered_html_sha256": FILES[slug][2],
                                "event_rows": len(events)} for slug, events in groups.items()},
        "event_rows": sum(map(len, groups.values())),
        "qualifications": dict(by_credential),
        "caveat": "TS 2026 annual plans can change. Written CBT venues and practical exam types depend on the credential and selected reservation. The posted date is not a guaranteed vacant seat. 2027 exact days are not in these files. Aviation English assessment and type rating are separate qualifications and were not imported.",
        "applied": args.apply,
    }
    if args.apply:
        with sqlite3.connect(DB, timeout=30) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            for qid in by_credential:
                record = connection.execute("SELECT id,name,family FROM qualification WHERE id=?", (qid,)).fetchone()
                if record != (qid, qid.removeprefix("NP:"), "national_professional"):
                    raise ValueError(f"TS credential catalog identity mismatch: {qid}, {record}")
            with connection:
                for slug, events in groups.items():
                    source = source_id(slug)
                    connection.execute("DELETE FROM exam_event WHERE source_id=?", (source,))
                    upsert_source(connection, {
                        "id": source, "title": "2026년도 항공분야 자격시험 자격별 시행일정",
                        "provider": "한국교통안전공단 항공자격처", "source_url": official_file(slug),
                        "raw_path": f"raw/kotsa_air_2026_{slug}.hwp",
                        "retrieved_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
                        "source_modified_at": "2025-12-04", "sha256": FILES[slug][1],
                        "rows": len(events),
                    })
                    connection.executemany(INSERT_EVENT, events)
    AUDIT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"event_rows": report["event_rows"], "qualifications": report["qualifications"],
                      "applied": args.apply}, ensure_ascii=False))


if __name__ == "__main__":
    main()
