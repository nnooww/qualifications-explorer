"""Collect the announced 2027 aquatic-disease-manager national exam date.

The Korean Institute of Maritime and Fisheries Technology announced this
individual examination before its annual schedule page moved to 2027.

    python collect_seaman_2027.py          # audit only
    python collect_seaman_2027.py --apply  # write one official record
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
SNAPSHOT = ROOT / "raw" / "seaman_2027_aquatic_disease_notice.json"
AUDIT = ROOT / "audit_seaman_2027.json"
SOURCE_ID = "seaman-2027-aquatic-disease-notice"
NOTICE_URL = ("https://lems.seaman.or.kr/CInformation/Notice/"
              "selectNoticeDetail.do?bbsSubSeq=BSUB_0000002916")
PROVIDER = "한국해양수산연수원"
NAME = "수산질병관리사"


def collect() -> dict:
    response = requests.get(NOTICE_URL, timeout=30)
    response.raise_for_status()
    soup = BeautifulSoup(response.content, "html.parser")
    tables = [table.get_text(" ", strip=True) for table in soup.select("table")]
    matches = [text for text in tables if "2027년 제24회 수산질병관리사 국가시험 시행 공고" in text]
    if len(matches) != 1:
        raise ValueError("The expected issuer announcement is absent or ambiguous")
    text = matches[0]
    required = (
        "1. 시행일시 : 2027. 1. 30.(토)",
        "2. 접수기간 : 2027. 1. 11.(월)",
        "~ 1. 13.(수)",
        "3. 시행장소 : 부산",
        "아산",
    )
    if not all(token in text for token in required):
        raise ValueError("The reviewed issuer schedule has changed")
    return {
        "qualification_name": NAME,
        "official_notice": NOTICE_URL,
        "published_on": "2026-10-28",
        "registration_start": "2027-01-11",
        "registration_end": "2027-01-13",
        "exam_start": "2027-01-30",
        "exam_end": "2027-01-30",
        "exam_start_time": "09:00",
        "exam_location": "부산(한국해양수산연수원 영도본원), 아산(선문대학교)",
        "raw_notice_text": text,
        "html_sha256": hashlib.sha256(response.content).hexdigest(),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    record = collect()
    retrieved = datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds")
    content = (json.dumps({"retrieved_at_kst": retrieved, **record},
                          ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    digest = hashlib.sha256(content).hexdigest()
    connection = sqlite3.connect(DB)
    try:
        connection.execute("PRAGMA foreign_keys=ON")
        rows = connection.execute(
            "SELECT id FROM qualification WHERE family='national_professional' "
            "AND name=? AND managing_body=?", (NAME, PROVIDER),
        ).fetchall()
        if len(rows) != 1:
            raise ValueError("The official exam has no unique catalog qualification")
        event = empty_event(f"{SOURCE_ID}:1", SOURCE_ID, 1, NAME, record)
        event.update(
            source_record_id="2027:24",
            source_record_url=NOTICE_URL,
            qualification_id=rows[0][0],
            qualification_type="국가전문자격",
            exam_title="제24회 수산질병관리사 국가시험",
            exam_kind="국가시험",
            round_label="제24회",
            phase="written",
            phase_raw="필기",
            schedule_year="2027",
            schedule_year_basis="official_exam_date",
            registration_start=record["registration_start"],
            registration_end=record["registration_end"],
            online_registration_raw="2027. 1. 11. ~ 1. 13.",
            online_registration_start=record["registration_start"],
            online_registration_end=record["registration_end"],
            exam_date_raw="2027. 1. 30.(토)",
            exam_start=record["exam_start"],
            exam_end=record["exam_end"],
            exam_start_time=record["exam_start_time"],
            exam_location=record["exam_location"],
        )
        report = {"source_id": SOURCE_ID, "source_url": NOTICE_URL,
                  "registration_start": record["registration_start"],
                  "registration_end": record["registration_end"],
                  "exam_start": record["exam_start"],
                  "qualification_id": rows[0][0], "applied": bool(args.apply)}
        if args.apply:
            SNAPSHOT.write_bytes(content)
            with connection:
                upsert_source(connection, {
                    "id": SOURCE_ID,
                    "title": "한국해양수산연수원 2027년 제24회 수산질병관리사 국가시험 공고",
                    "provider": PROVIDER,
                    "source_url": NOTICE_URL,
                    "raw_path": str(SNAPSHOT.relative_to(ROOT)).replace("\\", "/"),
                    "retrieved_at_kst": retrieved,
                    "source_modified_at": record["published_on"],
                    "sha256": digest,
                    "rows": 1,
                })
                connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
                connection.execute(INSERT_EVENT, event)
        AUDIT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                         encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False))
    finally:
        connection.close()


if __name__ == "__main__":
    main()
