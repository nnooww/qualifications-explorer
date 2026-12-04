"""Audit or import Samil's last 2026 round for three accounting exams.

The issuer's 2026 PDF gives the eighth round for 재경관리사 and 회계관리
1급/2급. It is kept separately from the already imported 2027 plan.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup
from pypdf import PdfReader

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "catalog.sqlite3"
AUDIT = ROOT / "audit_samil_2026_round8.json"
KST = timezone(timedelta(hours=9))
SOURCE_ID = "samil-2026-round8"
SOURCES = {
    "plan": {
        "url": "https://www.pwc.com/kr/ko/event/samilpwc_academy2026.pdf",
        "raw": "raw/samil_2026_round8_schedule_pdf_20261205.pdf",
        "sha256": "cd008f22896ef5a47ed2f7c2eb7bb872d7e0b74428e8ef08b5555588a2c94b44",
    },
    "finance_pqi": {
        "url": "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=192",
        "raw": "raw/samil_2026_round8_pqi_finance_20261205.html",
        "sha256": "1f58c5c19f1323f3c4f90489cc8e4dccb768aeaad14c9d8b3fa8af610fdd4f09",
    },
    "accounting_pqi": {
        "url": "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=191",
        "raw": "raw/samil_2026_round8_pqi_accounting_20261205.html",
        "sha256": "27ac42c005aa6aa5a602f569bc8391bfc1fbe2740a3511cc943e7542f4f45979",
    },
}
QUALIFICATIONS = {
    "P:2008-0106": ("재경관리사", None, "2008-0106"),
    "P:2008-0105": ("회계관리", "1급", "2008-0105"),
}


def checked_bytes(label: str) -> bytes:
    source = SOURCES[label]
    raw = (ROOT / source["raw"]).read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != source["sha256"]:
        raise ValueError(f"Official {label} archive SHA-256 changed: {digest}")
    return raw


def pqi_acquisitions(label: str, name: str, number: str) -> dict[str, int]:
    soup = BeautifulSoup(checked_bytes(label), "html.parser")
    text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))
    if not all(value in text for value in (name, "삼일회계법인", number)):
        raise ValueError(f"PQI identity changed for {number}")
    counts = {}
    for tr in soup.find_all("tr"):
        row = [cell.get_text(" ", strip=True) for cell in tr.find_all(["td", "th"])]
        if len(row) >= 7 and row[0] == "2025" and row[5].replace(",", "").isdigit():
            counts[row[1]] = int(row[5].replace(",", ""))
    return counts


def validate_sources() -> dict:
    pdf = ROOT / SOURCES["plan"]["raw"]
    checked_bytes("plan")
    with pdf.open("rb") as handle:
        reader = PdfReader(handle)
        if len(reader.pages) <= 44:
            raise ValueError("Samil official 2026 program page missing")
        page = re.sub(r"\s+", " ", reader.pages[44].extract_text())
    if not all(item in page for item in (
        "국가공인 회계관리자격시험",
        "재경관리사, 회계관리 1급, 2급",
        "2026 시험 안내",
        "8 11월 24일(화) ~ 12월 01일(화) 12월 19일(토) 12월 24일(목)",
        "제2008-0106호 재경관리사 / 제2008-0105호 회계관리 1급, 2급",
    )):
        raise ValueError("Samil eighth-round PDF details changed")
    finance = pqi_acquisitions("finance_pqi", "재경관리사", "2008-0106")
    accounting = pqi_acquisitions("accounting_pqi", "회계관리", "2008-0105")
    if (finance.get("없음(공인)", 0) < 1000
            or accounting.get("1급(공인)", 0) < 1000
            or accounting.get("2급(공인)", 0) < 1000):
        raise ValueError("Official PQI annual acquisition threshold not met")
    return {"finance_2025": finance, "accounting_2025": accounting}


def build_events() -> list[dict]:
    evidence = validate_sources()
    specs = (
        ("P:2008-0106", None),
        ("P:2008-0105", "1급"),
        ("P:2008-0105", "2급"),
    )
    events = []
    for qid, grade in specs:
        name = "재경관리사" if grade is None else "회계관리"
        number = qid[2:]
        label = name + (grade or "")
        event = empty_event(
            f"{SOURCE_ID}:{number}:{grade or 'all'}", SOURCE_ID, len(events) + 1,
            name, {"grade": grade, "official_pdf_sha256": SOURCES["plan"]["sha256"],
                   "pqi_2025_acquisitions": evidence},
        )
        event.update(
            source_record_id=f"pdf-page-45:2026-round8:{number}:{grade or 'all'}",
            source_record_url=SOURCES["plan"]["url"] + "#page=45",
            qualification_id=qid,
            qualification_type="공인민간자격",
            exam_title=f"2026년 {label} 제8회 시험",
            exam_kind="정기시험",
            round_label="제8회" + (f" {grade}" if grade else ""),
            phase="unspecified",
            phase_raw="시험",
            schedule_year="2026",
            schedule_year_basis="official_issuer_annual_pdf",
            registration_start="2026-11-24",
            registration_end="2026-12-01",
            online_registration_raw="2026년 11월 24일(화) ~ 12월 01일(화)",
            online_registration_start="2026-11-24",
            online_registration_end="2026-12-01",
            exam_date_raw="2026년 12월 19일(토)",
            exam_start="2026-12-19",
            exam_end="2026-12-19",
            result_date="2026-12-24",
        )
        events.append(event)
    return events


def verify_catalog(connection: sqlite3.Connection, events: list[dict]) -> None:
    for qid, (name, _grade, number) in QUALIFICATIONS.items():
        identity = connection.execute(
            "SELECT family,name,managing_body,status,registration_number,accredited "
            "FROM qualification WHERE id=?", (qid,),
        ).fetchone()
        if identity != ("private", name, "삼일회계법인", "등록완료", number, "공인"):
            raise ValueError(f"Samil PQI identity changed for {qid}: {identity}")
    for event in events:
        duplicate = connection.execute(
            """SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=?
               AND round_label=? AND source_id<>?""",
            (event["qualification_id"], event["exam_start"], event["round_label"], SOURCE_ID),
        ).fetchone()
        if duplicate:
            raise ValueError(f"Exam already recorded by another source: {duplicate[0]}")


def import_events(connection: sqlite3.Connection, events: list[dict]) -> dict:
    verify_catalog(connection, events)
    before = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
    old = connection.execute("SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,)).fetchone()[0]
    source = SOURCES["plan"]
    raw_path = ROOT / source["raw"]
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "삼일 PwC 아카데미 2026 국가공인 회계관리자격시험 제8회",
            "provider": "삼일회계법인",
            "source_url": source["url"] + "#page=45",
            "raw_path": source["raw"],
            "retrieved_at_kst": datetime.fromtimestamp(raw_path.stat().st_mtime, KST).isoformat(timespec="seconds"),
            "source_modified_at": None,
            "sha256": source["sha256"],
            "rows": len(events),
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, events)
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("Foreign-key violation after Samil import")
        after = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
        if after != before - old + len(events):
            raise ValueError("Unexpected Samil event count")
    return {"events_before": before, "events_after": after, "replaced_source_events": old}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DATABASE)
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    events = build_events()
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
        "pqi_acquisition_evidence": validate_sources(),
        "events": [{key: event[key] for key in (
            "id", "qualification_id", "round_label", "registration_start",
            "registration_end", "exam_start", "result_date", "source_record_url",
        )} for event in events],
        "existing_2027_samil_source_not_modified": "samil-2027-announcement",
        "import_applied": args.do_import,
        "import_outcome": outcome,
    }
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"events": len(events), "import_applied": args.do_import,
                      "outcome": outcome}, ensure_ascii=False))


if __name__ == "__main__":
    main()
