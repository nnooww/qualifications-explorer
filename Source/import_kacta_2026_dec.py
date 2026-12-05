"""Audit or import 한국세무사회's final 2026 exam round for three qualifications.

The 2026 plan is archived separately from the existing 2027 source. Run without
--import to validate the official sources and catalog without changing the DB.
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
DATABASE = ROOT / "catalog.sqlite3"
AUDIT = ROOT / "audit_kacta_2026_dec.json"
SOURCE_ID = "kacta-tax-exam-2026-december"
KST = timezone(timedelta(hours=9))
SOURCES = {
    "schedule": {
        "url": "https://license.kacta.or.kr/web/info/info_diary.aspx",
        "raw": "raw/kacta_2026_dec_schedule_20261205.html",
        "sha256": "72ba17bb87e2e749175806f02dd4c5647c59c922415deb87c318d74161394c1d",
    },
    "notice": {
        "url": "https://license.kacta.or.kr/web/notice/notice.aspx?dsp_mode=Show&sNo=2065",
        "raw": "raw/kacta_2026_dec_notice_20261205.html",
        "sha256": "9e66d177a5bec93d1e6b0ee4b8b03e13c99dc5e63a5f44e8e699f2e2ebe32661",
    },
    "notice_pdf": {
        "url": "https://license.kacta.or.kr/pds/SemuNotice/20261104/%EC%A0%9C129%ED%9A%8C%20%EC%A0%84%EC%82%B0%EC%84%B8%EB%AC%B4%ED%9A%8C%EA%B3%84%20%EB%93%B1%20%EC%9E%90%EA%B2%A9%EC%8B%9C%ED%97%98%20%EC%8B%9C%ED%96%89%20%EA%B3%B5%EA%B3%A0%EB%AC%B8.pdf",
        "raw": "raw/kacta_2026_dec_notice_pdf_20261205.pdf",
        "sha256": "dc563179c576ee9b0241c0268408e812b0cf28daaad4dad855d8a4f14e65f324",
    },
    "computerized_pqi": {
        "url": "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=421",
        "raw": "raw/kacta_2026_dec_pqi_computerized_20261205.html",
        "sha256": "96ec70f25878257e6655436482760e82fafb21ea1ae9cee2c5b9e83d96f2b700",
    },
    "tax_pqi": {
        "url": "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=423",
        "raw": "raw/kacta_2026_dec_pqi_tax_20261205.html",
        "sha256": "2538a50cb3abc3eba736cd974fc0ec6ddbf2bee9d284f872c0a351fd0644b36e",
    },
    "corporate_pqi": {
        "url": "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=422",
        "raw": "raw/kacta_2026_dec_pqi_corporate_20261205.html",
        "sha256": "4e2b13139bb02307524e618b8598ee0b8e9a64a51ea8f733021356d9c1f30379",
    },
}
SERIES = {
    "전산세무회계": {
        "qid": "P:2008-0259", "round": 129,
        "label": "전산세무 1,2급 전산회계 1,2급",
        "pqi": "computerized_pqi", "year": "2025", "grade": "전산회계1급(공인)",
    },
    "세무회계": {
        "qid": "P:2008-0261", "round": 126,
        "label": "세무회계 1,2,3급",
        "pqi": "tax_pqi", "year": "2008", "grade": "3급",
    },
    "기업회계": {
        "qid": "P:2008-0260", "round": 100,
        "label": "기업회계 1,2,3급",
        "pqi": "corporate_pqi", "year": "2016", "grade": "3급",
    },
}
HEADERS = ("종목 및 등급", "회차", "원서접수", "장소공고", "시험일자", "발표")
RANGE = re.compile(r"^(\d{2}\.\s*\d{2})\s*[∼~]\s*(\d{2}\.\s*\d{2})$")
SINGLE = re.compile(r"^(\d{2}\.\d{2})\(([월화수목금토일])\)$")
WEEKDAYS = "월화수목금토일"


def checked_bytes(label: str) -> bytes:
    source = SOURCES[label]
    raw = (ROOT / source["raw"]).read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != source["sha256"]:
        raise ValueError(f"Official {label} archive SHA-256 changed: {digest}")
    return raw


def official_day(raw: str) -> str:
    month, day = map(int, raw.replace(" ", "").split("."))
    return date(2026, month, day).isoformat()


def official_range(raw: str) -> tuple[str, str]:
    match = RANGE.fullmatch(raw.strip())
    if not match:
        raise ValueError(f"Unexpected official registration range: {raw}")
    start, end = map(official_day, match.groups())
    if end < start:
        raise ValueError(f"Reversed official registration range: {raw}")
    return start, end


def official_single(raw: str) -> str:
    match = SINGLE.fullmatch(raw.strip())
    if not match:
        raise ValueError(f"Unexpected official exam/result day: {raw}")
    day = official_day(match.group(1))
    if WEEKDAYS[date.fromisoformat(day).weekday()] != match.group(2):
        raise ValueError(f"Official date/weekday conflict: {raw}")
    return day


def parse_schedule() -> list[dict]:
    soup = BeautifulSoup(checked_bytes("schedule").decode("euc-kr"), "html.parser")
    if "2026년" not in soup.get_text(" ", strip=True):
        raise ValueError("Official 2026 plan header missing")
    entries = []
    for table in soup.select("table"):
        rows = table.find_all("tr")
        if not rows:
            continue
        heads = tuple(cell.get_text(" ", strip=True)
                      for cell in rows[0].find_all("th", recursive=False))
        if heads != HEADERS:
            continue
        first = rows[1].find_all("td", recursive=False)
        if len(rows) != 7 or len(first) != 6 or first[0].get("rowspan") != "6":
            raise ValueError("Official 2026 schedule table structure changed")
        label = first[0].get_text(" ", strip=True)
        series = next((name for name, spec in SERIES.items()
                       if label == spec["label"]), None)
        if series is None:
            raise ValueError(f"Unexpected official exam series: {label}")
        final = [cell.get_text(" ", strip=True)
                 for cell in rows[-1].find_all("td", recursive=False)]
        if len(final) != 5 or final[0] != f"제{SERIES[series]['round']}회":
            raise ValueError(f"Official final round changed: {series}: {final}")
        registration_start, registration_end = official_range(final[1])
        venue_start, venue_end = official_range(final[2])
        exam_day = official_single(final[3])
        result_day = official_single(final[4])
        if not (registration_start == "2026-11-05"
                and registration_end == "2026-11-11"
                and venue_start == "2026-11-30"
                and venue_end == exam_day == "2026-12-05"
                and result_day == "2026-12-24"):
            raise ValueError(f"Official December dates changed: {series}: {final}")
        entries.append({
            "series": series,
            "round": SERIES[series]["round"],
            "registration_start": registration_start,
            "registration_end": registration_end,
            "venue_announcement_start": venue_start,
            "venue_announcement_end": venue_end,
            "exam_start": exam_day,
            "result_date": result_day,
            "official_row": dict(zip(HEADERS[1:], final)),
        })
    if len(entries) != 3 or {entry["series"] for entry in entries} != set(SERIES):
        raise ValueError("Expected three distinct final 2026 exam series")
    return entries


def pqi_thresholds() -> dict[str, dict]:
    evidence = {}
    for name, spec in SERIES.items():
        soup = BeautifulSoup(checked_bytes(spec["pqi"]), "html.parser")
        text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))
        if not all(term in text for term in (name, "한국세무사회", spec["qid"][2:])):
            raise ValueError(f"PQI registered qualification identity changed: {name}")
        matching = []
        for tr in soup.find_all("tr"):
            row = [cell.get_text(" ", strip=True) for cell in tr.find_all(["td", "th"])]
            if len(row) >= 7 and row[0] == spec["year"] and row[1] == spec["grade"]:
                matching.append(row)
        if len(matching) != 1:
            raise ValueError(f"PQI acquisition evidence changed: {name}")
        acquisitions = int(matching[0][5].replace(",", ""))
        if acquisitions <= 1000:
            raise ValueError(f"PQI cumulative threshold not demonstrated: {name}")
        evidence[name] = {"year": spec["year"], "grade": spec["grade"],
                          "acquisitions_in_one_year": acquisitions,
                          "minimum_cumulative_acquisitions": acquisitions,
                          "source_url": SOURCES[spec["pqi"]]["url"]}
    return evidence


def build_events() -> tuple[list[dict], dict]:
    checked_bytes("notice")
    checked_bytes("notice_pdf")
    evidence = pqi_thresholds()
    events = []
    for entry in parse_schedule():
        name = entry["series"]
        spec = SERIES[name]
        event = empty_event(
            f"{SOURCE_ID}:{name}:{entry['round']}", SOURCE_ID, len(events) + 1,
            name, entry["official_row"],
        )
        event.update(
            source_record_id=f"{name}:{entry['round']}",
            source_record_url=SOURCES["schedule"]["url"],
            qualification_id=spec["qid"],
            qualification_type="private",
            exam_title=f"2026년 제{entry['round']}회 {name} 자격시험",
            exam_kind="한국세무사회 자격시험",
            round_label=f"제{entry['round']}회",
            phase="unspecified",
            schedule_year="2026",
            schedule_year_basis="official_page_header",
            registration_start=entry["registration_start"],
            registration_end=entry["registration_end"],
            exam_date_raw=entry["official_row"]["시험일자"],
            exam_start=entry["exam_start"],
            exam_end=entry["exam_start"],
            result_date=entry["result_date"],
        )
        events.append(event)
    return events, evidence


def verify_catalog(connection: sqlite3.Connection, events: list[dict]) -> None:
    for name, spec in SERIES.items():
        qid = spec["qid"]
        row = connection.execute(
            "SELECT family,name,managing_body,status,registration_number "
            "FROM qualification WHERE id=?", (qid,),
        ).fetchone()
        if row != ("private", name, "한국세무사회", "등록완료", qid[2:]):
            raise ValueError(f"Catalog qualification identity changed: {qid}: {row}")
    for event in events:
        duplicate = connection.execute(
            "SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=? "
            "AND round_label=? AND source_id<>?",
            (event["qualification_id"], event["exam_start"],
             event["round_label"], SOURCE_ID),
        ).fetchone()
        if duplicate:
            raise ValueError(f"Exam already recorded by another source: {duplicate[0]}")


def import_events(connection: sqlite3.Connection, events: list[dict]) -> dict:
    verify_catalog(connection, events)
    before = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
    old = connection.execute("SELECT COUNT(*) FROM exam_event WHERE source_id=?",
                             (SOURCE_ID,)).fetchone()[0]
    source = SOURCES["schedule"]
    raw_path = ROOT / source["raw"]
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "한국세무사회 2026년 자격시험 마지막 회차",
            "provider": "한국세무사회",
            "source_url": source["url"],
            "raw_path": source["raw"],
            "retrieved_at_kst": datetime.fromtimestamp(raw_path.stat().st_mtime, KST).isoformat(timespec="seconds"),
            "source_modified_at": None,
            "sha256": source["sha256"],
            "rows": len(events),
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, events)
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("Foreign-key violation after KACTA import")
        after = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
        if after != before - old + len(events):
            raise ValueError("Unexpected KACTA event count")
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
        "events": [{key: event[key] for key in (
            "id", "qualification_id", "round_label", "registration_start",
            "registration_end", "exam_start", "result_date", "source_record_url",
        )} for event in events],
        "existing_2027_source_not_modified": "kacpta-tax-exam-2027",
        "import_applied": args.do_import,
        "import_outcome": outcome,
    }
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n",
                                 encoding="utf-8")
    print(json.dumps({"events": len(events), "import_applied": args.do_import,
                      "outcome": outcome}, ensure_ascii=False))


if __name__ == "__main__":
    main()
