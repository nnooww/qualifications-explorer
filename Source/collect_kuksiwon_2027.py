"""Collect announced 2027 national health examination dates from Kuksiwon.

Each row is read from the issuing body's current profession schedule page. A
missing or changed 2027 row stops the import; no prior-year dates are projected.

    python collect_kuksiwon_2027.py          # inspect current pages and audit
    python collect_kuksiwon_2027.py --apply  # also save snapshot and DB rows
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "catalog.sqlite3"
SNAPSHOT = ROOT / "raw" / "kuksiwon_2027_profession_schedules.json"
AUDIT = ROOT / "audit_kuksiwon_2027.json"
SOURCE_ID = "kuksiwon-2027-profession-pages"
PROVIDER = "한국보건의료인국가시험원"
INDEX_URL = "https://www.kuksiwon.or.kr/cnt/c_1/view.do?seq=7"

# These profession pages had an explicitly printed 2027 exam date on
# 2026-11-24. Other pages with only 2027 result dates are excluded.
TARGETS = {
    "의사": ("01", "written"),
    "치과의사": ("02", "written"),
    "한의사": ("03", "written"),
    "간호사": ("05", "written"),
    "조산사": ("04", "written"),
    "약사": ("06", "written"),
    "한약사": ("24", "written"),
    "의지·보조기 기사": ("27", "practical"),
    "보건교육사": ("31", "written"),
    "장애인재활상담사": ("41", "written"),
    "보조공학사": ("16", "written"),
}
FULL_DATE = re.compile(r"(?P<year>20\d{2})\.\s*(?P<month>\d{1,2})\.\s*(?P<day>\d{1,2})\.")
RANGE_END = re.compile(r"~\s*(?:(?P<year>20\d{2})\.\s*)?(?:(?P<month>\d{1,2})\.\s*)?(?P<day>\d{1,2})\.")


def iso(match: re.Match[str]) -> str:
    return date(int(match.group("year")), int(match.group("month")),
                int(match.group("day"))).isoformat()


def period(text: str, *, year: int | None = None) -> tuple[str, str]:
    """Parse an explicitly printed start and its abbreviated same-year end."""
    starts = [match for match in FULL_DATE.finditer(text)
              if year is None or int(match.group("year")) == year]
    if len(starts) != 1:
        raise ValueError(f"Expected one explicit {year or ''} date: {text!r}")
    start_match = starts[0]
    start = iso(start_match)
    remainder = text[start_match.end():]
    end_match = RANGE_END.search(remainder)
    if end_match:
        end_year = int(end_match.group("year") or start_match.group("year"))
        end_month = int(end_match.group("month") or start_match.group("month"))
        end = date(end_year, end_month, int(end_match.group("day"))).isoformat()
    else:
        end = start
    if end < start:
        raise ValueError(f"Exam or registration range runs backwards: {text!r}")
    return start, end


def schedule_row(soup: BeautifulSoup, prefix: str) -> str:
    rows = [row.get_text(" ", strip=True) for row in soup.select("table tr")]
    matching = [row for row in rows if row.startswith(prefix)]
    if len(matching) != 1:
        raise ValueError(f"Expected one {prefix!r} table row; found {len(matching)}")
    return matching[0]


def collect_page(name: str, url: str, phase: str) -> dict:
    response = requests.get(url, timeout=30)
    response.raise_for_status()
    soup = BeautifulSoup(response.content, "html.parser")
    exam_raw = schedule_row(soup, "시험시행")
    if "2027." not in exam_raw:
        raise ValueError(f"The official page no longer shows a 2027 exam: {name}")
    registration_raw = schedule_row(soup, "응시원서 접수")
    result_raw = schedule_row(soup, "최종합격자 발표")

    # Orthotics has separate written and practical dates in the same cell.
    if phase == "practical":
        for label, raw in (("exam", exam_raw), ("registration", registration_raw),
                           ("result", result_raw)):
            if "실기 :" not in raw:
                raise ValueError(f"The {label} practical date is no longer explicit: {name}")
        exam_part = exam_raw.split("실기 :", 1)[1].split("[", 1)[0]
        registration_part = registration_raw.split("실기 :", 1)[1].split("[", 1)[0]
        result_part = result_raw.split("실기 :", 1)[1].split("[", 1)[0]
    else:
        exam_part = exam_raw.split("[", 1)[0]
        registration_part = registration_raw.split("[", 1)[0]
        result_part = result_raw.split("[", 1)[0]

    exam_start, exam_end = period(exam_part, year=2027)
    registration_start, registration_end = period(registration_part)
    result_date, result_date_end = period(result_part, year=2027)
    if registration_end > exam_start or result_date < exam_end:
        raise ValueError(f"Official date order disagrees for {name}")
    return {
        "name": name,
        "url": url,
        "phase": phase,
        "html_sha256": hashlib.sha256(response.content).hexdigest(),
        "registration_raw": registration_raw,
        "registration_start": registration_start,
        "registration_end": registration_end,
        "exam_raw": exam_raw,
        "exam_start": exam_start,
        "exam_end": exam_end,
        "result_raw": result_raw,
        "result_date": result_date,
        "result_date_end": result_date_end,
    }


def collect() -> list[dict]:
    response = requests.get(INDEX_URL, timeout=30)
    response.raise_for_status()
    soup = BeautifulSoup(response.content, "html.parser")
    links = {link.get_text(" ", strip=True): urljoin(INDEX_URL, link["href"])
             for link in soup.select("a[href]") if "itm_seq=" in link["href"]}
    jobs = []
    for name, (code, phase) in TARGETS.items():
        url = links.get(name)
        if not url or f"itm_seq={code}" not in url:
            raise ValueError(f"Official index has no expected profession link: {name}")
        jobs.append((name, url, phase))
    with ThreadPoolExecutor(max_workers=6) as executor:
        records = list(executor.map(lambda args: collect_page(*args), jobs))
    return records


def qualification_id(connection: sqlite3.Connection, name: str) -> tuple[str, str]:
    # The index puts a space before 기사; the catalog does not.
    normalized = name.replace(" ", "")
    matches = [(identifier, official_name) for identifier, official_name in connection.execute(
        "SELECT id, name FROM qualification WHERE family='national_professional' "
        "AND managing_body=?", (PROVIDER,)
    ) if official_name.replace(" ", "") == normalized]
    if len(matches) != 1:
        raise ValueError(f"No unique issuer-and-name catalog match: {name!r}")
    return matches[0]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    records = collect()
    if len(records) != len(TARGETS):
        raise ValueError("A target profession schedule was not collected")
    captured_at = datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds")
    payload = {"source_url": INDEX_URL, "retrieved_at_kst": captured_at,
               "records": records}
    content = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    sha256 = hashlib.sha256(content).hexdigest()
    connection = sqlite3.connect(DATABASE)
    try:
        connection.execute("PRAGMA foreign_keys=ON")
        events = []
        for index, record in enumerate(records, start=1):
            identifier, official_name = qualification_id(connection, record["name"])
            event = empty_event(f"{SOURCE_ID}:{index}", SOURCE_ID, index,
                                official_name, record)
            event.update(
                source_record_id=f"2027:{TARGETS[record['name']][0]}",
                source_record_url=record["url"],
                qualification_id=identifier,
                qualification_type="국가전문자격",
                exam_title=f"{official_name} 국가시험",
                exam_kind="국가시험",
                phase=record["phase"],
                phase_raw="실기" if record["phase"] == "practical" else "필기",
                schedule_year="2027",
                schedule_year_basis="official_exam_date",
                registration_start=record["registration_start"],
                registration_end=record["registration_end"],
                online_registration_raw=record["registration_raw"],
                online_registration_start=record["registration_start"],
                online_registration_end=record["registration_end"],
                exam_date_raw=record["exam_raw"],
                exam_start=record["exam_start"],
                exam_end=record["exam_end"],
                result_date=record["result_date"],
                result_date_end=record["result_date_end"],
            )
            events.append(event)
        report = {
            "source_id": SOURCE_ID,
            "source_url": INDEX_URL,
            "retrieved_at_kst": captured_at,
            "candidate_events": len(events),
            "records": [{key: record[key] for key in
                         ("name", "url", "phase", "exam_start", "exam_end")}
                        for record in records],
            "applied": bool(args.apply),
        }
        if args.apply:
            SNAPSHOT.write_bytes(content)
            with connection:
                upsert_source(connection, {
                    "id": SOURCE_ID,
                    "title": "국시원 직종별 2027년 국가시험 일정",
                    "provider": PROVIDER,
                    "source_url": INDEX_URL,
                    "raw_path": str(SNAPSHOT.relative_to(ROOT)),
                    "retrieved_at_kst": captured_at,
                    "sha256": sha256,
                    "rows": len(events),
                })
                connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
                connection.executemany(INSERT_EVENT, events)
        AUDIT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                         encoding="utf-8")
        print(json.dumps({"candidate_events": len(events),
                          "applied": bool(args.apply),
                          "audit_path": str(AUDIT)}, ensure_ascii=False))
    finally:
        connection.close()


if __name__ == "__main__":
    main()
