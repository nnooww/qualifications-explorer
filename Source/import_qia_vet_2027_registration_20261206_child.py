"""Verify and optionally add the official 2027 veterinarian exam registration period.

The QIA notice moved to apqa.go.kr. Its result date is a deadline ("before
January 22"), not an exact publication date, so result_date remains empty.
Run without --apply to produce only an audit. --apply updates one saved event.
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


ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "catalog.sqlite3"
HTML = ROOT / "raw/qia_vet_2027_official_20261206_child.html"
PDF = ROOT / "raw/qia_vet_2027_notice_20261206_child.pdf"
AUDIT = ROOT / "audit_qia_vet_2027_registration_20261206_child.json"
NOTICE_URL = "https://www.apqa.go.kr/bbs/openAdm/viewInfoDataWebAction.do?id=228890&type=4"
PDF_URL = "https://www.apqa.go.kr/downloadInfoDataWebAction.do?id=228891"
HTML_SHA256 = "b839eee811d03c736a138e617fa951aaa1d83584194ee985584ba891646546b3"
PDF_SHA256 = "11aa0ae8c895c294d030c3426176bc882fde6a7da1d2df89a1026b30886b553d"
EVENT_ID = "qia-veterinary-2027:71"
SOURCE_ID = "qia-veterinary-2027"


def pinned_bytes(path: Path, expected_hash: str) -> bytes:
    content = path.read_bytes()
    if hashlib.sha256(content).hexdigest() != expected_hash:
        raise ValueError(f"Official snapshot changed: {path}")
    return content


def official_record() -> dict:
    page = pinned_bytes(HTML, HTML_SHA256).decode("utf-8", errors="replace")
    pdf = pinned_bytes(PDF, PDF_SHA256)
    if not pdf.startswith(b"%PDF"):
        raise ValueError("QIA attachment is not a PDF")
    pdf_text = re.sub(
        r"\s+", "", "".join(page.extract_text() for page in PdfReader(PDF).pages[:3])
    )
    for phrase in (
        "농림축산검역본부공고제2026-325호",
        "2027년도제71회수의사국가시험시행공고",
        "2027.1.15.(금)09:00",
        "2026.11.16.(월)09:00",
        "2026.11.20.(금)18:00",
        "2027.1.22.(금)이전",
    ):
        if phrase not in pdf_text:
            raise ValueError(f"Official QIA PDF differs from the page: {phrase}")
    text = re.sub(r"\s+", "", BeautifulSoup(page, "html.parser").get_text(" ", strip=True))
    required = (
        "2027년도제71회수의사국가시험시행공고",
        "농림축산검역본부공고제2026-325호",
        "○시험일시:2027.1.15.(금)09:00∼16:30",
        "○응시원서접수기간:2026.11.16.(월)09:00～2026.11.20.(금)18:00",
        "○합격자발표:2027.1.22.(금)이전",
    )
    for phrase in required:
        if phrase not in text:
            raise ValueError(f"Official QIA notice is missing: {phrase}")
    return {
        "qualification_id": "NP:수의사",
        "exam_start": "2027-01-15",
        "registration_start": "2026-11-16",
        "registration_end": "2026-11-20",
        "registration_raw": "2026. 11. 16.(월) 09:00 ～ 2026. 11. 20.(금) 18:00",
        "result_date": None,
        "result_deadline_raw": "2027. 1. 22.(금) 이전",
        "official_url": NOTICE_URL,
        "official_pdf_url": PDF_URL,
        "official_notice": "농림축산검역본부 공고 제2026-325호",
        "html_sha256": HTML_SHA256,
        "pdf_sha256": PDF_SHA256,
    }


def audited_event(connection: sqlite3.Connection) -> dict:
    connection.row_factory = sqlite3.Row
    row = connection.execute(
        "SELECT id,source_id,qualification_id,exam_start,registration_start,"
        "registration_end,result_date,raw_payload_json FROM exam_event WHERE id=?",
        (EVENT_ID,),
    ).fetchone()
    if row is None or row["source_id"] != SOURCE_ID or row["qualification_id"] != "NP:수의사" or row["exam_start"] != "2027-01-15":
        raise ValueError("The saved veterinarian event no longer matches this official notice")
    if row["result_date"] is not None:
        raise ValueError("A separately verified exact result date now exists; review before updating")
    for field, expected in (("registration_start", "2026-11-16"), ("registration_end", "2026-11-20")):
        if row[field] not in (None, expected):
            raise ValueError(f"Saved {field} conflicts with the official notice")
    return dict(row)


def apply(connection: sqlite3.Connection, event: dict, record: dict) -> None:
    payload = json.loads(event["raw_payload_json"])
    payload.update(record)
    timestamp = datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds")
    with connection:
        connection.execute(
            "UPDATE source_dataset SET title=?,source_url=?,raw_path=?,"
            "retrieved_at_kst=?,sha256=? WHERE id=?",
            ("2027년도 제71회 수의사국가시험 시행 공고", NOTICE_URL,
             "raw/qia_vet_2027_official_20261206_child.html", timestamp,
             HTML_SHA256, SOURCE_ID),
        )
        connection.execute(
            "UPDATE exam_event SET source_record_url=?,registration_start=?,"
            "registration_end=?,online_registration_raw=?,online_registration_start=?,"
            "online_registration_end=?,in_person_registration_raw=?,"
            "in_person_registration_start=?,in_person_registration_end=?,"
            "raw_payload_json=? WHERE id=?",
            (NOTICE_URL, record["registration_start"], record["registration_end"],
             record["registration_raw"], record["registration_start"],
             record["registration_end"], record["registration_raw"],
             record["registration_start"], record["registration_end"],
             json.dumps(payload, ensure_ascii=False, sort_keys=True), EVENT_ID),
        )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--database", type=Path, default=DATABASE)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    record = official_record()
    with sqlite3.connect(args.database) as connection:
        event = audited_event(connection)
        if args.apply:
            apply(connection, event, record)
    audit = {
        "checked_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "applied": args.apply,
        "event_id": EVENT_ID,
        "before": {key: event[key] for key in ("registration_start", "registration_end", "result_date")},
        "verified": record,
        "exact_result_date_published": False,
        "note": "The official result notice says no later than 2027-01-22, not an exact date.",
    }
    AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(audit, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
