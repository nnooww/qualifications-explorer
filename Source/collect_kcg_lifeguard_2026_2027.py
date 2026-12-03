"""Snapshot the Coast Guard's published lifeguard exams and import valid dates.

The official table is paginated and includes cancelled sittings.  This importer
keeps every table row in a dated raw snapshot, but saves only active future
exams.  Venues sharing a grade, stage, date, and registration window become
one search-facing event; their individual rows remain in the raw payload.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
RAW = ROOT / "raw" / "kcg_lifeguard_exam_20261125.json"
AUDIT = ROOT / "audit_kcg_lifeguard_2026_2027.json"
SOURCE_ID = "kcg-lifeguard-live-20261125"
URL = "https://imsm.kcg.go.kr/CLMS/main/emg/ExamScheYearList.do"
NOTICE_URL = (
    "https://imsm.kcg.go.kr/CLMS/main/cen/selectBoardArticle.do"
    "?bbsId=BBS_0000000000007&nttId=609"
)
DAY = date(2026, 11, 25)
DATE = re.compile(r"20\d{2}-\d{2}-\d{2}")


def fetch_page(year: int, page: int) -> dict:
    start = "2026-11-25" if year == 2026 else "2027-01-01"
    end = f"{year}-12-31"
    params = {
        "pageIndex": str(page), "searchCrqfcKind": "", "searchExmrKind": "",
        "exmrDeBgnde": start, "exmrDeEndde": end, "areaCd": "", "exmrId": "",
    }
    response = requests.post(URL, data=params, timeout=25)
    response.raise_for_status()
    html = response.content
    soup = BeautifulSoup(html, "html.parser")
    rows = []
    for tr in soup.select("table tr"):
        cells = [td.get_text(" ", strip=True) for td in tr.find_all("td", recursive=False)]
        if len(cells) == 8 and DATE.search(" ".join(cells)):
            rows.append(cells)
    return {
        "year": year, "page": page, "request": params,
        "html_sha256": hashlib.sha256(html).hexdigest(), "rows": rows,
    }


def collect() -> None:
    # The public listing changes as new venues and sessions are added.  As of
    # 2026-12-03 it has four 2026 pages and eleven 2027 pages.  Fetch several
    # empty pages beyond each year; fail if the last probed page becomes full.
    pages = [(2026, n) for n in range(1, 7)] + [(2027, n) for n in range(1, 16)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        fetched = list(pool.map(lambda pair: fetch_page(*pair), pages))
    by_year = defaultdict(list)
    for page in fetched:
        by_year[page["year"]].append(page)
    for year, items in by_year.items():
        nonempty = [item["page"] for item in items if item["rows"]]
        if not nonempty or nonempty != list(range(1, max(nonempty) + 1)):
            raise ValueError(f"Non-contiguous or empty Coast Guard pages for {year}: {nonempty}")
        if items[-1]["rows"]:
            raise ValueError(f"Additional Coast Guard pages exist for {year}; expand the probe")
    snapshot = {
        "source_url": URL, "notice_url": NOTICE_URL,
        "retrieved_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "pages": [page for page in fetched if page["rows"]],
    }
    RAW.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Saved {sum(len(p['rows']) for p in snapshot['pages'])} official table rows to {RAW}")


def parsed_row(cells: list[str], page: dict, row_number: int) -> dict:
    grade, stage, location, registration, exam, hours, capacity, operator = cells
    reg_dates, exam_dates = DATE.findall(registration), DATE.findall(exam)
    if len(reg_dates) != 2 or len(exam_dates) != 1:
        raise ValueError(f"Unparseable Coast Guard exam row: {cells}")
    return {
        "grade": grade, "stage": stage, "location": location,
        "registration_start": reg_dates[0], "registration_end": reg_dates[1],
        "exam_date": exam_dates[0], "exam_raw": exam, "hours": hours,
        "capacity": capacity, "operator": operator,
        "source_page": page["page"], "source_year": page["year"],
        "source_row_on_page": row_number,
    }


def prepared(snapshot: dict) -> tuple[list[dict], list[dict], list[dict]]:
    valid, skipped, suspicious = [], [], []
    for page in snapshot["pages"]:
        for index, cells in enumerate(page["rows"], 1):
            row = parsed_row(cells, page, index)
            name = row["location"]
            if any(marker in name for marker in ("미시행", "취소", "접수인원미달")):
                row["reason"] = "cancelled_or_not_held"
                skipped.append(row)
            elif date.fromisoformat(row["exam_date"]) < DAY:
                row["reason"] = "past_exam"
                skipped.append(row)
            elif (
                date.fromisoformat(row["registration_end"])
                > date.fromisoformat(row["exam_date"])
                or (date.fromisoformat(row["exam_date"]) - date.fromisoformat(row["registration_start"])).days > 120
            ):
                row["reason"] = "chronologically_suspicious"
                suspicious.append(row)
            else:
                valid.append(row)
    return valid, skipped, suspicious


def events(valid: list[dict]) -> list[dict]:
    grouped = defaultdict(list)
    for row in valid:
        key = (
            row["grade"], row["stage"], row["exam_date"],
            row["registration_start"], row["registration_end"],
        )
        grouped[key].append(row)
    out = []
    for line, (key, rows) in enumerate(sorted(grouped.items()), 1):
        grade, stage, exam_day, reg_start, reg_end = key
        identifier = f"{SOURCE_ID}:{grade}:{stage}:{exam_day}:{reg_start}:{reg_end}"
        raw = {"official_notice": NOTICE_URL, "official_table_rows": rows}
        event = empty_event(identifier, SOURCE_ID, line, "수상구조사", raw)
        phase = "written" if stage == "필기" else "practical_or_oral" if stage == "면접" else "practical"
        event.update(
            source_record_id=f"{grade}:{stage}:{exam_day}:{reg_start}:{reg_end}",
            source_record_url=URL,
            qualification_id="NP:수상구조사",
            qualification_type="국가전문자격",
            exam_title=f"수상구조사 {grade} {stage} 자격시험",
            exam_kind="국가전문자격시험",
            round_label=f"{grade} {stage}",
            phase=phase, phase_raw=stage,
            schedule_year=exam_day[:4], schedule_year_basis="official_exam_listing",
            registration_start=reg_start, registration_end=reg_end,
            exam_date_raw=exam_day, exam_start=exam_day, exam_end=exam_day,
            exam_start_time=rows[0]["hours"].split("~")[0].strip() if len(rows) == 1 else None,
            exam_location=rows[0]["location"] if len(rows) == 1 else None,
        )
        out.append(event)
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collect", action="store_true")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.collect:
        collect()
    snapshot = json.loads(RAW.read_text(encoding="utf-8"))
    valid, skipped, suspicious = prepared(snapshot)
    ready = events(valid)
    digest = hashlib.sha256(RAW.read_bytes()).hexdigest()
    audit = {
        "source_id": SOURCE_ID, "source_url": URL, "notice_url": NOTICE_URL,
        "schedule_change_notice": (
            "The Coast Guard's 2026-11-23 notice says announced 2027 sittings may "
            "change with venue/operator plans and instructs applicants to reconfirm "
            "each sitting two months before the exam. The center plans to announce "
            "2027 first-half and second-half calendars in batches."
        ),
        "retrieved_at_kst": snapshot["retrieved_at_kst"], "raw_sha256": digest,
        "page_count": len(snapshot["pages"]),
        "raw_rows": sum(len(p["rows"]) for p in snapshot["pages"]),
        "valid_rows": len(valid), "grouped_events": len(ready),
        "cancelled_or_past_rows": len(skipped), "suspicious_rows": suspicious,
        "date_range": [min(e["exam_start"] for e in ready), max(e["exam_start"] for e in ready)],
        "event_count_by_year": {
            year: sum(e["schedule_year"] == year for e in ready) for year in ("2026", "2027")
        },
        "applied": args.apply,
    }
    if args.apply:
        with sqlite3.connect(DB, timeout=30) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            if connection.execute("SELECT id FROM qualification WHERE id='NP:수상구조사'").fetchone() is None:
                raise ValueError("National lifeguard qualification is missing")
            with connection:
                upsert_source(connection, {
                    "id": SOURCE_ID, "title": "해양경찰청 수상구조사 자격시험 현황",
                    "provider": "해양경찰청 수상구조사 자격관리본부", "source_url": URL,
                    "raw_path": str(RAW.relative_to(ROOT)).replace("\\", "/"),
                    "retrieved_at_kst": snapshot["retrieved_at_kst"],
                    "source_modified_at": None, "sha256": digest,
                    "rows": audit["raw_rows"],
                })
                connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
                connection.executemany(INSERT_EVENT, ready)
    AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in audit.items() if key != "suspicious_rows"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
