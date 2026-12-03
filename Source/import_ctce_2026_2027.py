"""Import published CTCE coding and app-development qualification dates.

The 2027 PDF separates CDT instructor tests, CDT grades 1–3, and ADT grades
1–3. The December 2026 tests have separate official notices. The ADT notice
has an impossible result year, so that result date is deliberately omitted.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import fitz
from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
AUDIT = ROOT / "audit_ctce_2026_2027.json"
SOURCES = {
    "annual": {
        "id": "ctce-2027-annual", "raw": ROOT / "raw" / "ctce_2027_annual.pdf",
        "sha": "653d6e09e7ed46e12cdc826a5c55f7d6a749053875313b1fc3b5467522374dac",
        "url": "https://www.ctce.or.kr/examguide/board.html?bcode=1&bidx=261&boardMode=view",
        "title": "2027년도 창의융합인재교육원 자격검정 연간일정", "modified": "2026-11-10",
    },
    "cdt_2026": {
        "id": "ctce-cdt-2026-2612", "raw": ROOT / "raw" / "ctce_cdt_2026_2612_notice.html",
        "sha": "33fb061533cdaa3e94888f0395423ee6ff129651fbac7c8b57f454ec63610afb",
        "url": "https://www.ctce.or.kr/examguide/board.html?bcode=1&bidx=259&boardMode=view",
        "title": "제2612회 코딩창의개발능력 정기검정 접수안내", "modified": "2026-11-09",
    },
    "adt_2026": {
        "id": "ctce-adt-2026-2604", "raw": ROOT / "raw" / "ctce_adt_2026_2604_notice.html",
        "sha": "c4d68e17f80cd9ac66b8a1c6ddd0cca32035774e17fe5695a174bb2b1df71f23",
        "url": "https://www.ctce.or.kr/examguide/board.html?bcode=1&bidx=260&boardMode=view",
        "title": "제2612(2604)회 앱창의개발능력 정기검정 접수안내", "modified": "2026-11-09",
    },
}
IDENTITIES = {
    "CDT": ("P:2016-005355", "코딩창의개발능력(CDT)", "2016-005355"),
    "ADT": ("P:2016-005354", "앱창의개발능력(ADT)", "2016-005354"),
}
PROVIDER = "사단법인 창의융합인재교육원"
HEADER = ["종목", "등급", "회차", "접수기간", "수험표 공고", "시험일", "합격자 발표"]
REGISTRATION = re.compile(r"(\d{4})\.(\d{2})\.(\d{2})\s*~\s*(\d{2})\.(\d{2})")


def checked_raw(source: dict) -> bytes:
    raw = source["raw"].read_bytes()
    if hashlib.sha256(raw).hexdigest() != source["sha"]:
        raise ValueError(f"Official CTCE source changed: {source['raw']}")
    return raw


def _date(value: str) -> str:
    if not re.fullmatch(r"\d{4}\.\d{2}\.\d{2}", value):
        raise ValueError(f"Unexpected CTCE date: {value!r}")
    return date.fromisoformat(value.replace(".", "-")).isoformat()


def _pdf_section(lines: list[str], start: int) -> list[dict]:
    rows = []
    index = start + len(HEADER)
    while index < len(lines) and re.fullmatch(r"제27\d{2}회", lines[index]):
        round_value, registration, ticket, exam, result = lines[index:index + 5]
        match = REGISTRATION.fullmatch(registration)
        if not match:
            raise ValueError(f"Unexpected CTCE registration period: {registration!r}")
        reg_start = f"{match[1]}-{match[2]}-{match[3]}"
        reg_end = f"{match[1]}-{match[4]}-{match[5]}"
        row = {
            "round": int(round_value[1:-1]), "registration_start": reg_start,
            "registration_end": reg_end, "ticket_date": _date(ticket),
            "exam_date": _date(exam), "result_date": _date(result),
        }
        if not (date.fromisoformat(reg_start) < date.fromisoformat(reg_end)
                < date.fromisoformat(row["ticket_date"])
                < date.fromisoformat(row["exam_date"])
                < date.fromisoformat(row["result_date"])):
            raise ValueError(f"Invalid CTCE date order: {row}")
        if date.fromisoformat(row["exam_date"]).weekday() != 5:
            raise ValueError(f"CTCE exam is not a Saturday: {row}")
        rows.append(row)
        index += 5
    return rows


def annual_rows() -> list[dict]:
    raw = checked_raw(SOURCES["annual"])
    notice = checked_raw({
        "raw": ROOT / "raw" / "ctce_2027_annual_notice.html",
        "sha": "556add56ce52f1cc7ed498c85dd4c8f42ac07fe9154e6c6911006f910d567408",
    })
    page = BeautifulSoup(notice, "html.parser")
    if "2027년도 창의융합인재교육원 자격검정 연간일정" not in page.get_text(" ", strip=True):
        raise ValueError("CTCE annual announcement title changed")
    if not page.find("a", href=re.compile(r"File20261110102432825740\.pdf")):
        raise ValueError("CTCE annual PDF is no longer linked from the announcement")
    with fitz.open(stream=raw, filetype="pdf") as document:
        if len(document) != 1:
            raise ValueError("Expected one-page CTCE annual plan")
        lines = document[0].get_text().splitlines()
    starts = [i for i in range(len(lines) - len(HEADER))
              if lines[i:i + len(HEADER)] == HEADER]
    if len(starts) != 2:
        raise ValueError("Expected two CTCE annual schedule tables")
    first, second = _pdf_section(lines, starts[0]), _pdf_section(lines, starts[1])
    if len(first) != 15 or len(second) != 4:
        raise ValueError("Expected 15 CDT and 4 ADT official 2027 rounds")
    if ([row["round"] for row in first[:3]] != [2701, 2702, 2703]
            or [row["round"] for row in first[3:]] != list(range(2701, 2713))
            or [row["round"] for row in second] != list(range(2701, 2705))):
        raise ValueError("CTCE round numbers changed")
    if not {"코딩창의개발능력", "앱창의개발능력", "지도사"}.issubset(set(lines)):
        raise ValueError("CTCE qualification headings changed")
    output = []
    for index, row in enumerate(first):
        output.append({**row, "kind": "CDT", "grade_scope": "지도사" if index < 3 else "1급, 2급, 3급"})
    output.extend({**row, "kind": "ADT", "grade_scope": "1급, 2급, 3급"} for row in second)
    if (output[0]["exam_date"] != "2027-04-17"
            or output[3]["exam_date"] != "2027-01-16"
            or output[-1]["exam_date"] != "2027-12-18"):
        raise ValueError("Reviewed CTCE 2027 dates changed")
    return output


def current_notice(kind: str) -> dict:
    source = SOURCES[f"{kind.lower()}_2026"]
    page = BeautifulSoup(checked_raw(source), "html.parser")
    text = page.get_text(" ", strip=True)
    identifier, name, registration = IDENTITIES[kind]
    if (f"제{registration}호" not in text or name not in text
            or "2026.12.19." not in text or "2026년 11월 16일" not in text
            or "11월 23일" not in text):
        raise ValueError(f"CTCE {kind} notice identity or date changed")
    if kind == "CDT":
        if "2027년 01월 08일" not in text:
            raise ValueError("CTCE CDT 2026 result date changed")
        result = "2027-01-08"
        round_value = 2612
        grade_scope = "지도사, 1급, 2급, 3급"
    else:
        # The ADT notice says 2026-01-08 after its 2026-12-19 exam.
        # Preserve the exam date but never present that impossible result date.
        if "2026년 01월 08일" not in text:
            raise ValueError("CTCE ADT result-date typo changed; review source")
        result = None
        round_value = 2604
        grade_scope = "전문가, 1급, 2급, 3급"
    row = {
        "kind": kind, "round": round_value, "grade_scope": grade_scope,
        "registration_start": "2026-11-16", "registration_end": "2026-11-23",
        "exam_date": "2026-12-19", "result_date": result,
    }
    return row


def catalog_identities(connection: sqlite3.Connection) -> None:
    for kind, (identifier, name, registration) in IDENTITIES.items():
        row = connection.execute(
            "SELECT id,name,family,managing_body,status,registration_number "
            "FROM qualification WHERE id=?", (identifier,),
        ).fetchone()
        if row != (identifier, name, "private", PROVIDER, "등록완료", registration):
            raise ValueError(f"CTCE {kind} PQI identity changed: {row}")


def event_for(row: dict, source: dict, index: int) -> dict:
    identifier, name, _ = IDENTITIES[row["kind"]]
    grade_slug = "instructor" if row["grade_scope"] == "지도사" else "regular"
    event = empty_event(f"{source['id']}:{row['kind']}:{grade_slug}:{row['round']}",
                        source["id"], index, name, row)
    event.update(
        source_record_id=f"{row['kind']}:{grade_slug}:{row['round']}",
        source_record_url=source["url"], qualification_id=identifier,
        qualification_type="등록민간자격",
        exam_title=f"제{row['round']}회 {name} {row['grade_scope']} 정기검정",
        exam_kind=f"정기검정, {row['grade_scope']}",
        round_label=f"제{row['round']}회 ({row['grade_scope']})",
        phase="unspecified", phase_raw=f"{row['grade_scope']} 검정",
        schedule_year=row["exam_date"][:4], schedule_year_basis="official_issuer_annual_plan"
        if source["id"] == SOURCES["annual"]["id"] else "official_issuer_announcement",
        registration_start=row["registration_start"], registration_end=row["registration_end"],
        online_registration_raw=f"{row['registration_start']}~{row['registration_end']}",
        online_registration_start=row["registration_start"],
        online_registration_end=row["registration_end"],
        exam_date_raw=row["exam_date"], exam_start=row["exam_date"],
        exam_end=row["exam_date"], result_date=row["result_date"],
    )
    return event


def import_events(connection: sqlite3.Connection, grouped: dict[str, list[dict]]) -> None:
    connection.execute("PRAGMA foreign_keys = ON")
    with connection:
        for key, events in grouped.items():
            source = SOURCES[key]
            upsert_source(connection, {
                "id": source["id"], "title": source["title"], "provider": PROVIDER,
                "source_url": source["url"],
                "raw_path": str(source["raw"].relative_to(ROOT)).replace("\\", "/"),
                "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
                "source_modified_at": source["modified"], "sha256": source["sha"],
                "rows": len(events),
            })
            connection.execute("DELETE FROM exam_event WHERE source_id=?", (source["id"],))
            connection.executemany(INSERT_EVENT, events)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    rows = {
        "annual": annual_rows(), "cdt_2026": [current_notice("CDT")],
        "adt_2026": [current_notice("ADT")],
    }
    with sqlite3.connect(args.database, timeout=30) as connection:
        catalog_identities(connection)
        grouped = {key: [event_for(row, SOURCES[key], i)
                         for i, row in enumerate(items, start=1)]
                   for key, items in rows.items()}
        if args.do_import:
            import_events(connection, grouped)
    args.audit_output.write_text(json.dumps({
        "sources": {key: {"url": source["url"], "sha256": source["sha"]}
                    for key, source in SOURCES.items()},
        "annual_notice_sha256": "556add56ce52f1cc7ed498c85dd4c8f42ac07fe9154e6c6911006f910d567408",
        "events": rows,
        "adt_2026_result_note": "Official notice says 2026-01-08 after 2026-12-19 exam; result_date omitted.",
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import,
                      "by_source": {key: len(items) for key, items in grouped.items()}}))


if __name__ == "__main__":
    main()
