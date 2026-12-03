"""Import the Korean Tax Accountants Association's official 2027 exam plan.

    python import_tax_society_2027.py --collect  # save official HTML, manifest, audit
    python import_tax_society_2027.py            # audit saved HTML and catalog
    python import_tax_society_2027.py --apply    # replace only this source's rows

The official table lists one exam day for each series and round. The
computerized tax exam combines theory and practice in that one session, so
this importer deliberately does not fabricate separate written/practical
dates. Nothing for 2028 is inferred.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests
from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
RAW = ROOT / "raw" / "kacpta_tax_exam_2027.html"
MANIFEST = ROOT / "kacpta_2027_manifest.json"
AUDIT = ROOT / "audit_kacpta_2027_events.json"
SOURCE_URL = "https://license.kacta.or.kr/web/info/info_diary_2027.aspx"
SOURCE_ID = "kacpta-tax-exam-2027"
KST = timezone(timedelta(hours=9))
HEADERS = ("종목 및 등급", "회차", "원서접수", "장소공고", "시험일자", "발표")
SERIES = {
    "전산세무회계": {
        "label": "전산세무 1,2급 전산회계 1,2급",
        "first_round": 130,
        "registration_number": "2008-0259",
    },
    "세무회계": {
        "label": "세무회계 1,2,3급",
        "first_round": 127,
        "registration_number": "2008-0261",
    },
    "기업회계": {
        "label": "기업회계 1,2,3급",
        "first_round": 101,
        "registration_number": "2008-0260",
    },
}
WEEKDAYS = "월화수목금토일"
RANGE = re.compile(r"^(\d{2}\.\d{2})\s*[∼~]\s*(\d{2}\.\d{2})$")
SINGLE = re.compile(r"^(\d{2}\.\d{2})\(([월화수목금토일])\)$")
ROUND = re.compile(r"^(\d{3})회$")


def official_day(text: str) -> str:
    if not re.fullmatch(r"\d{2}\.\d{2}", text):
        raise ValueError(f"Unexpected 2027 date: {text}")
    month, day = map(int, text.split("."))
    return date(2027, month, day).isoformat()


def official_range(text: str) -> tuple[str, str]:
    match = RANGE.fullmatch(text.strip())
    if not match:
        raise ValueError(f"Unexpected official date range: {text}")
    start, end = map(official_day, match.groups())
    if end < start:
        raise ValueError(f"Reversed official date range: {text}")
    return start, end


def official_single(text: str) -> str:
    match = SINGLE.fullmatch(text.strip())
    if not match:
        raise ValueError(f"Unexpected official exam/result date: {text}")
    day = official_day(match.group(1))
    if WEEKDAYS[date.fromisoformat(day).weekday()] != match.group(2):
        raise ValueError(f"Official date/weekday conflict: {text}")
    return day


def parse_official_html(raw: bytes) -> list[dict]:
    html = raw.decode("euc-kr")
    soup = BeautifulSoup(html, "html.parser")
    if "2027" not in soup.get_text(" ", strip=True):
        raise ValueError("Official page does not identify the 2027 schedule")
    tables = []
    for table in soup.select("table"):
        rows = table.find_all("tr")
        if not rows:
            continue
        headers = tuple(cell.get_text(" ", strip=True)
                        for cell in rows[0].find_all("th", recursive=False))
        if headers == HEADERS:
            tables.append(rows[1:])
    if len(tables) != len(SERIES):
        raise ValueError("Expected exactly three official 2027 exam series")

    entries: list[dict] = []
    seen_series: set[str] = set()
    for rows in tables:
        if len(rows) != 6:
            raise ValueError("Expected six rounds in each official exam series")
        first_cells = rows[0].find_all("td", recursive=False)
        if len(first_cells) != 6 or first_cells[0].get("rowspan") != "6":
            raise ValueError("Official exam series table structure changed")
        label = first_cells[0].get_text(" ", strip=True)
        series = next((name for name, spec in SERIES.items()
                       if label == spec["label"]), None)
        if series is None or series in seen_series:
            raise ValueError(f"Unrecognized or duplicate official exam series: {label}")
        seen_series.add(series)

        for position, row in enumerate(rows):
            cells = [cell.get_text(" ", strip=True)
                     for cell in row.find_all("td", recursive=False)]
            if position == 0:
                cells = cells[1:]
            if len(cells) != 5:
                raise ValueError("Official exam row structure changed")
            round_text, registration_text, venue_text, exam_text, result_text = cells
            match = ROUND.fullmatch(round_text)
            expected_round = SERIES[series]["first_round"] + position
            if not match or int(match.group(1)) != expected_round:
                raise ValueError(f"Official round sequence changed: {series} {round_text}")
            registration_start, registration_end = official_range(registration_text)
            venue_start, venue_end = official_range(venue_text)
            exam_day = official_single(exam_text)
            result_day = official_single(result_text)
            if not (registration_end <= venue_start <= venue_end
                    and venue_end == exam_day and exam_day <= result_day):
                raise ValueError(f"Official date order changed: {series} {round_text}")
            entries.append({
                "series": series,
                "round": expected_round,
                "registration_start": registration_start,
                "registration_end": registration_end,
                "venue_announcement_start": venue_start,
                "venue_announcement_end": venue_end,
                "exam_start": exam_day,
                "exam_end": exam_day,
                "result_date": result_day,
                "official_row": {
                    "series_label": label,
                    "round": round_text,
                    "registration": registration_text,
                    "venue_announcement": venue_text,
                    "exam": exam_text,
                    "result": result_text,
                },
            })
    if seen_series != set(SERIES) or len(entries) != 18:
        raise ValueError("Official 2027 exam series are incomplete")
    return entries


def collect() -> dict:
    response = requests.get(SOURCE_URL, timeout=(10, 30))
    response.raise_for_status()
    if response.url != SOURCE_URL:
        raise ValueError("Official schedule redirected to a different page")
    raw = response.content
    entries = parse_official_html(raw)
    RAW.parent.mkdir(parents=True, exist_ok=True)
    temporary = RAW.with_suffix(".html.part")
    temporary.write_bytes(raw)
    temporary.replace(RAW)
    manifest = {
        "source_id": SOURCE_ID,
        "source_url": SOURCE_URL,
        "retrieved_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "raw_path": str(RAW.relative_to(ROOT)).replace("\\", "/"),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "bytes": len(raw),
        "rows": len(entries),
        "series": {name: 6 for name in SERIES},
    }
    MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def checked_source() -> tuple[dict, list[dict]]:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    raw = RAW.read_bytes()
    if (manifest.get("source_id") != SOURCE_ID or manifest.get("source_url") != SOURCE_URL
            or manifest.get("raw_path") != str(RAW.relative_to(ROOT)).replace("\\", "/")
            or manifest.get("sha256") != hashlib.sha256(raw).hexdigest()
            or manifest.get("bytes") != len(raw)):
        raise ValueError("Saved official HTML does not match its manifest")
    entries = parse_official_html(raw)
    if manifest.get("rows") != len(entries):
        raise ValueError("Saved official row count changed")
    return manifest, entries


def validate_targets(connection: sqlite3.Connection) -> dict[str, str]:
    targets = {}
    for name, spec in SERIES.items():
        registration = spec["registration_number"]
        rows = connection.execute(
            "SELECT id,name,family,registration_number,managing_body,status "
            "FROM qualification WHERE registration_number=?", (registration,)
        ).fetchall()
        if len(rows) != 1:
            raise ValueError(f"Expected exactly one registered qualification: {registration}")
        row = rows[0]
        if (row["id"] != f"P:{registration}" or row["name"] != name
                or row["family"] != "private" or row["registration_number"] != registration
                or row["managing_body"] != "한국세무사회" or row["status"] != "등록완료"):
            raise ValueError(f"Qualification identity/status changed: {registration}")
        targets[name] = row["id"]
    return targets


def event_for(entry: dict, source_row: int, target_id: str) -> dict:
    series = entry["series"]
    round_no = entry["round"]
    event = empty_event(
        f"{SOURCE_ID}:{series}:{round_no}", SOURCE_ID, source_row, series,
        entry["official_row"],
    )
    event.update(
        source_record_id=f"{series}:{round_no}",
        source_record_url=SOURCE_URL,
        qualification_id=target_id,
        qualification_type="private",
        exam_title=f"2027년 제{round_no}회 {series} 자격시험",
        exam_kind="한국세무사회 자격시험",
        round_label=f"제{round_no}회",
        phase="unspecified",
        schedule_year="2027",
        schedule_year_basis="official_page_header",
        registration_start=entry["registration_start"],
        registration_end=entry["registration_end"],
        exam_date_raw=entry["official_row"]["exam"],
        exam_start=entry["exam_start"],
        exam_end=entry["exam_end"],
        result_date=entry["result_date"],
    )
    return event


def import_events(connection: sqlite3.Connection, manifest: dict,
                  entries: list[dict], targets: dict[str, str]) -> None:
    source = {
        "id": SOURCE_ID,
        "title": "한국세무사회 2027년 국가공인자격시험 시험일정",
        "provider": "한국세무사회",
        "source_url": SOURCE_URL,
        "raw_path": manifest["raw_path"],
        "retrieved_at_kst": manifest["retrieved_at_kst"],
        "source_modified_at": None,
        "sha256": manifest["sha256"],
        "rows": len(entries),
    }
    with connection:
        upsert_source(connection, source)
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        for index, entry in enumerate(entries, start=1):
            connection.execute(INSERT_EVENT, event_for(entry, index, targets[entry["series"]]))


def audit(manifest: dict, entries: list[dict], targets: dict[str, str]) -> dict:
    result = {
        "source_url": SOURCE_URL,
        "retrieved_at_kst": manifest["retrieved_at_kst"],
        "raw_path": manifest["raw_path"],
        "sha256": manifest["sha256"],
        "rows": len(entries),
        "by_series": dict(Counter(entry["series"] for entry in entries)),
        "qualification_ids": targets,
        "events": [{key: value for key, value in entry.items() if key != "official_row"}
                   for entry in entries],
        "phase_note": "공식 표의 한 시험일만 저장했으며 필기와 실기를 별도 날짜로 추정하지 않음",
        "year_2028": "공식 일정 미확인, 가져오지 않음",
    }
    AUDIT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collect", action="store_true", help="Download the official 2027 HTML first")
    parser.add_argument("--apply", action="store_true", help="Replace only this official source's events")
    args = parser.parse_args()
    if args.collect:
        collect()
    manifest, entries = checked_source()
    with closing(sqlite3.connect(DB)) as connection:
        connection.row_factory = sqlite3.Row
        targets = validate_targets(connection)
        result = audit(manifest, entries, targets)
        if args.apply:
            import_events(connection, manifest, entries, targets)
    print(json.dumps({"rows": result["rows"], "by_series": result["by_series"],
                      "applied": args.apply, "audit": str(AUDIT)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
