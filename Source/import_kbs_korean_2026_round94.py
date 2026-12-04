"""Audit or import KBS한국어능력시험 제94회 from the issuer's current notice.

Without --import, this validates the archived official pages and writes an audit.
The existing 2027 제95회~제100회 source is outside this importer's scope.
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

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "catalog.sqlite3"
AUDIT = ROOT / "audit_kbs_korean_2026_round94.json"
KST = timezone(timedelta(hours=9))
QID = "P:2008-0050"
NAME = "KBS한국어능력시험"
BODY = "KBS한국방송공사"
SOURCE_ID = "kbs-korean-2026-round94"
SOURCES = {
    "round": {
        "url": "https://www.kbskorean.org/klt/exam-apply/schedule/134",
        "raw": "raw/kbs_korean_2026_round94_round_20261205.html",
        "sha256": "d06ffb637a06673de2a516c1a066f5ca09a1030491e67e747a298bf3923dd2f0",
    },
    "notice": {
        "url": "https://www.kbskorean.org/articles/notice/detail/552",
        "raw": "raw/kbs_korean_2026_round94_notice_20261205.html",
        "sha256": "ca61a04f3a9b46a1f8932d4cceedf039b2c83cb11baffcab085e792f265971f5",
    },
    "pqi": {
        "url": "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=100",
        "raw": "raw/kbs_korean_2026_round94_pqi_20261205.html",
        "sha256": "660581b27ba6f3244df6190202a99fbb546f7a1f559d74d790c7a695963c41d8",
    },
}


def checked_soup(label: str) -> BeautifulSoup:
    source = SOURCES[label]
    raw = (ROOT / source["raw"]).read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != source["sha256"]:
        raise ValueError(f"Official {label} archive SHA-256 changed: {digest}")
    return BeautifulSoup(raw, "html.parser")


def clean_text(label: str) -> str:
    return re.sub(r"\s+", " ", checked_soup(label).get_text(" ", strip=True))


def validate_sources() -> dict:
    round_text = clean_text("round")
    if "[제94회] KBS한국어능력시험 시험일" not in round_text:
        raise ValueError("Wrong KBS round page")
    fragment = round_text.split("[제94회] KBS한국어능력시험 시험일", 1)[1].split("접수마감", 1)[0]
    expected = (
        "2026.12.20. (일) 오전 10:00",
        "접수기간 2026.11.02. (월) 오전 09:00 ~ 2026.12.04. (금) 오후 06:00",
        "추가 접수기간 2026.12.05. (토) 오전 09:00 ~ 2026.12.13. (일) 오후 06:00",
        "성적발표 2026.12.31. (목)",
    )
    if not all(item in fragment for item in expected):
        raise ValueError("KBS 제94회 dates changed on the official round page")

    notice = clean_text("notice")
    if not all(item in notice for item in (
        "제94회 KBS한국어능력시험 시행 안내",
        "국가공인 민간자격 시험 제94회 KBS한국어능력시험",
        "시험일시: 2026년 12월 20일(일) 10:00~12:00",
        "접수 기간: 2026년 11월 2일(월) 09:00 ~ 12월 4일(금) 18:00",
        "추가 접수: 2026년 12월 5일(토) 09:00 ~ 12월 13일(일) 18:00",
    )):
        raise ValueError("KBS 제94회 issuer notice changed")

    pqi = checked_soup("pqi")
    pqi_text = re.sub(r"\s+", " ", pqi.get_text(" ", strip=True))
    if not all(item in pqi_text for item in (NAME, BODY, "2008-0050")):
        raise ValueError("PQI qualification identity changed")
    rows = [[cell.get_text(" ", strip=True) for cell in tr.find_all(["td", "th"])]
            for tr in pqi.find_all("tr")]
    acquired_2025 = sum(int(row[5].replace(",", "")) for row in rows
                        if len(row) >= 7 and row[0] == "2025" and row[5].replace(",", "").isdigit())
    if acquired_2025 < 1000:
        raise ValueError(f"Official 2025 acquisitions below threshold: {acquired_2025}")
    return {"pqi_2025_acquisitions": acquired_2025}


def build_events() -> list[dict]:
    evidence = validate_sources()
    event = empty_event(
        f"{SOURCE_ID}:94", SOURCE_ID, 1, NAME,
        {"official_notice_sha256": {key: source["sha256"] for key, source in SOURCES.items()},
         "pqi_2025_acquisitions": evidence["pqi_2025_acquisitions"],
         "additional_registration_start": "2026-12-05",
         "additional_registration_end": "2026-12-13"},
    )
    event.update(
        source_record_id="kbs-klt-2026-94",
        source_record_url=SOURCES["round"]["url"],
        qualification_id=QID,
        qualification_type="공인민간자격",
        exam_title="2026년 제94회 KBS한국어능력시험",
        exam_kind="정기시험",
        round_label="제94회",
        phase="unspecified",
        phase_raw="시험",
        schedule_year="2026",
        schedule_year_basis="official_issuer_round_page_and_notice",
        registration_start="2026-11-02",
        registration_end="2026-12-04",
        online_registration_raw=(
            "정규 2026-11-02~2026-12-04; 추가 2026-12-05~2026-12-13"
        ),
        online_registration_start="2026-11-02",
        online_registration_end="2026-12-04",
        exam_date_raw="2026년 12월 20일(일) 10:00~12:00",
        exam_start="2026-12-20",
        exam_end="2026-12-20",
        result_date="2026-12-31",
    )
    return [event]


def verify_catalog(connection: sqlite3.Connection, events: list[dict]) -> None:
    identity = connection.execute(
        "SELECT family,name,managing_body,status,registration_number FROM qualification WHERE id=?",
        (QID,),
    ).fetchone()
    if identity != ("private", NAME, BODY, "등록완료", "2008-0050"):
        raise ValueError(f"KBS qualification identity changed: {identity}")
    for event in events:
        duplicate = connection.execute(
            """SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=?
               AND round_label=? AND source_id<>?""",
            (QID, event["exam_start"], event["round_label"], SOURCE_ID),
        ).fetchone()
        if duplicate:
            raise ValueError(f"Exam already recorded by another source: {duplicate[0]}")


def import_events(connection: sqlite3.Connection, events: list[dict]) -> dict:
    verify_catalog(connection, events)
    before = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
    old = connection.execute("SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,)).fetchone()[0]
    source = SOURCES["round"]
    raw_path = ROOT / source["raw"]
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "제94회 KBS한국어능력시험 접수 및 시험 안내",
            "provider": "KBS한국어진흥원",
            "source_url": source["url"],
            "raw_path": source["raw"],
            "retrieved_at_kst": datetime.fromtimestamp(raw_path.stat().st_mtime, KST).isoformat(timespec="seconds"),
            "source_modified_at": "2026-11-02",
            "sha256": source["sha256"],
            "rows": len(events),
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, events)
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("Foreign-key violation after KBS import")
        after = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
        if after != before - old + len(events):
            raise ValueError("Unexpected KBS event count")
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
        "qualification_id": QID,
        "registration_number": "2008-0050",
        "managing_body": BODY,
        "pqi_2025_acquisitions": validate_sources()["pqi_2025_acquisitions"],
        "official_sources": SOURCES,
        "events": [{key: event[key] for key in (
            "id", "round_label", "registration_start", "registration_end",
            "exam_start", "exam_end", "result_date", "source_record_url",
        )} for event in events],
        "existing_2027_rounds_not_modified": "제95회~제100회",
        "import_applied": args.do_import,
        "import_outcome": outcome,
    }
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"events": len(events), "import_applied": args.do_import, "outcome": outcome}, ensure_ascii=False))


if __name__ == "__main__":
    main()
