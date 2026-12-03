"""Import announced venue-specific winter exams from the KBIA application list."""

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
AUDIT = ROOT / "audit_kbia_cafe_2026_winter.json"
SOURCE_URL = "http://www.baristaschool.or.kr/shop_contents/myboard_list.htm?myboard_code=app&page={}"
SNAPSHOT_DAY = date(2026, 11, 25)
PAGES = {
    1: ("57266ad73483c4944626f609cf4258794c839f13a326efa33366ddbcbf39ba2d"),
    2: ("16310e2852a0cce15976797a15737df5bdb8beb53307177baa6713fde0beef37"),
    3: ("4175c2ece2a4166c2740262d0a93427bb4a8923e466fe9bf1f045e0c3f4510f9"),
}
TARGETS = {
    "카페바리스타2급": ("P:2015-000114", "카페바리스타", "2급", "barista2"),
    "카페바리스타1급": ("P:2015-000114", "카페바리스타", "1급", "barista1"),
    "핸드드립전문가": ("P:2015-000120", "핸드드립전문가", "단일등급", "handdrip"),
    "라떼아트전문가": ("P:2015-000100", "라떼아트전문가", "등급없음", "latte"),
    "티소믈리에(Teasommelier)": (
        "P:2025-002982", "티소믈리에(Teasommelier)", "단일등급", "tea"
    ),
}
DATE_PATTERN = re.compile(r"(20\d\d-\d\d-\d\d)")
REGISTRATION_PATTERN = re.compile(r"^(20\d\d-\d\d-\d\d)~(20\d\d-\d\d-\d\d)일$")


def official_rows() -> tuple[dict[int, list[dict]], list[dict]]:
    by_page: dict[int, list[dict]] = {}
    excluded: list[dict] = []
    for page, expected_hash in PAGES.items():
        raw_path = ROOT / "raw" / f"kbia_cafe_barista_2026_page{page}.html"
        raw = raw_path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != expected_hash:
            raise ValueError(f"KBIA page {page} changed; review before importing")
        soup = BeautifulSoup(raw, "html.parser")
        text = soup.get_text(" ", strip=True)
        if not all(identifier.removeprefix("P:") in text for identifier, *_ in TARGETS.values()):
            raise ValueError(f"KBIA registration identities missing on page {page}")
        tables = [table for table in soup.select("table")
                  if "자격종목" in table.get_text(" ", strip=True)
                  and "시험일자" in table.get_text(" ", strip=True)]
        if len(tables) != 1:
            raise ValueError(f"Expected one KBIA schedule table on page {page}")
        headers = [cell.get_text(" ", strip=True)
                   for cell in tables[0].select("tr")[0].select("th,td")]
        if headers != ["자격종목", "시험장소선택", "시험구분", "원서접수기간",
                       "시험일자", "시험시간", "합격자발표"]:
            raise ValueError(f"KBIA page {page} columns changed")
        rows = []
        for row_number, tr in enumerate(tables[0].select("tr")[1:], start=2):
            fields = [cell.get_text(" ", strip=True) for cell in tr.select("td")]
            if len(fields) != 7:
                continue
            labels = [label.strip() for label in fields[0].split(",") if label.strip()]
            targets = [label for label in labels if label in TARGETS]
            if not targets:
                continue
            exam_match = DATE_PATTERN.search(fields[4])
            if not exam_match:
                raise ValueError(f"Missing KBIA exam date, page {page} row {row_number}")
            exam_day = date.fromisoformat(exam_match[1])
            if exam_day < SNAPSHOT_DAY:
                continue
            registration = REGISTRATION_PATTERN.fullmatch(fields[3])
            result_match = DATE_PATTERN.search(fields[6])
            time_match = re.fullmatch(r"(\d{1,2})시", fields[5])
            stage = fields[2].strip(", ")
            if not registration or not result_match or not time_match or stage not in {"필기", "실기"}:
                raise ValueError(f"Incomplete KBIA event, page {page} row {row_number}")
            reg_start = date.fromisoformat(registration[1])
            reg_end = date.fromisoformat(registration[2])
            result_day = date.fromisoformat(result_match[1])
            if not reg_start <= reg_end < exam_day <= result_day:
                excluded.append({
                    "page": page, "row": row_number, "reason": "chronology_conflict",
                    "labels": targets, "exam_date": exam_day.isoformat(),
                    "result_date": result_day.isoformat(),
                })
                continue
            for label in targets:
                rows.append({
                    "page": page, "row": row_number, "label": label,
                    "venue": fields[1], "stage": stage,
                    "registration_start": reg_start.isoformat(),
                    "registration_end": reg_end.isoformat(),
                    "exam_date": exam_day.isoformat(),
                    "exam_start_time": f"{int(time_match[1]):02d}:00",
                    "result_date": result_day.isoformat(),
                })
        by_page[page] = rows
    return by_page, excluded


def catalog_identities(connection: sqlite3.Connection, by_page: dict[int, list[dict]]) -> None:
    labels = {row["label"] for rows in by_page.values() for row in rows}
    for label in labels:
        identifier, name, grade, _ = TARGETS[label]
        row = connection.execute(
            "SELECT id,name,grade,managing_body,status,registration_number,family "
            "FROM qualification WHERE id=?", (identifier,),
        ).fetchone()
        expected = (identifier, name,
                    "2급,1급,3급" if identifier == "P:2015-000114" else grade,
                    "주식회사 한국바리스타산업진흥원", "등록완료",
                    identifier.removeprefix("P:"), "private")
        if row != expected:
            raise ValueError(f"KBIA PQI identity changed for {label}: {row}")


def build_events(by_page: dict[int, list[dict]]) -> dict[int, list[dict]]:
    events: dict[int, list[dict]] = {}
    for page, rows in by_page.items():
        source_id = f"kbia-cafe-2026-p{page}"
        page_events = []
        for row in rows:
            identifier, _, _, code = TARGETS[row["label"]]
            event = empty_event(f"{source_id}:r{row['row']}:{code}", source_id,
                                row["row"], row["label"], row)
            event.update(
                source_record_id=f"page{page}:row{row['row']}:{code}",
                source_record_url=SOURCE_URL.format(page),
                qualification_id=identifier, qualification_type="등록민간자격",
                exam_title=f"{row['label']} {row['stage']} ({row['venue']})",
                exam_kind="시험장별 접수", round_label=row["venue"],
                phase="written" if row["stage"] == "필기" else "practical",
                phase_raw=row["stage"], schedule_year="2026",
                schedule_year_basis="official_issuer_announcement",
                registration_start=row["registration_start"],
                registration_end=row["registration_end"],
                online_registration_raw=(
                    f"{row['registration_start']}~{row['registration_end']}"
                ),
                online_registration_start=row["registration_start"],
                online_registration_end=row["registration_end"],
                exam_date_raw=row["exam_date"], exam_start=row["exam_date"],
                exam_end=row["exam_date"],
                exam_start_time=row["exam_start_time"],
                exam_location=row["venue"], result_date=row["result_date"],
            )
            page_events.append(event)
        events[page] = page_events
    return events


def import_events(connection: sqlite3.Connection, events: dict[int, list[dict]]) -> None:
    connection.execute("PRAGMA foreign_keys = ON")
    with connection:
        for page, expected_hash in PAGES.items():
            source_id = f"kbia-cafe-2026-p{page}"
            source = {
                "id": source_id,
                "title": f"한국바리스타산업진흥원 2026년 접수 목록 {page}페이지",
                "provider": "한국바리스타산업진흥원",
                "source_url": SOURCE_URL.format(page),
                "raw_path": f"raw/kbia_cafe_barista_2026_page{page}.html",
                "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
                "source_modified_at": None, "sha256": expected_hash,
                "rows": 20,
            }
            upsert_source(connection, source)
            connection.execute("DELETE FROM exam_event WHERE source_id=?", (source_id,))
            connection.executemany(INSERT_EVENT, events[page])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    by_page, excluded = official_rows()
    with sqlite3.connect(args.database, timeout=30) as connection:
        catalog_identities(connection, by_page)
        events = build_events(by_page)
        if args.do_import:
            import_events(connection, events)
    args.audit_output.write_text(json.dumps({
        "source_pages": {str(page): {"url": SOURCE_URL.format(page), "sha256": digest}
                         for page, digest in PAGES.items()},
        "included_events": {str(page): len(rows) for page, rows in events.items()},
        "excluded_rows": excluded,
        "scope": "Venue-specific announced sessions only; excludes conflicting dates",
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import,
                      "events": sum(map(len, events.values())),
                      "excluded_rows": len(excluded)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
