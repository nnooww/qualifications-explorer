"""Import the published Q-Net 2027 social worker first-grade exam.

The Q-Net schedule and its HRDK/MOHW announcement were saved as exact official
HTML snapshots. The source-specific importer keeps the generic social-worker
catalog record and the Q-Net first-grade record in sync.

    python import_qnet_welfare_2027.py
    python import_qnet_welfare_2027.py --apply
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
SCHEDULE = ROOT / "raw" / "qnet_welfare_2027_schedule.html"
NOTICE = ROOT / "raw" / "qnet_welfare_2027_notice.html"
AUDIT = ROOT / "audit_qnet_welfare_2027.json"
SOURCE_ID = "qnet-2027-welfare-25"
SCHEDULE_URL = "https://www.q-net.or.kr/man001.do?gId=52&gSite=L"
NOTICE_URL = "https://www.q-net.or.kr/man004.do?ARTL_SEQ=5279324&BOARD_ID=Q001&gId=52&gSite=L&id=man00402"
SCHEDULE_SHA256 = "9b3553a6e47caa4f52ab6b6b7e40d3a4db2dd9e46221f46412358fd1b851fde0"
NOTICE_SHA256 = "1ca7b2db693d83511b18e5c4038e37f43250f9e2aab26f17f57f5de33b2e3066"
DATE_RANGE = re.compile(r"^(\d{4})\.(\d{2})\.(\d{2}) ~ (\d{4})\.(\d{2})\.(\d{2})$")
QUALIFICATIONS = (("NP:사회복지사", "사회복지사"), ("QN:S:9738", "사회복지사 1급"))


def checked_html(path: Path, digest: str) -> BeautifulSoup:
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"Official Q-Net snapshot changed: {path.name}")
    return BeautifulSoup(data, "html.parser")


def date_range(value: str) -> tuple[str, str]:
    match = DATE_RANGE.fullmatch(value.strip())
    if not match:
        raise ValueError(f"Unexpected Q-Net date range: {value!r}")
    parts = match.groups()
    return (f"{parts[0]}-{parts[1]}-{parts[2]}",
            f"{parts[3]}-{parts[4]}-{parts[5]}")


def official_record() -> dict:
    notice = checked_html(NOTICE, NOTICE_SHA256).get_text(" ", strip=True)
    if "2027년도 제25회 사회복지사 1급 국가시험 시행계획 공고" not in notice:
        raise ValueError("The social-worker official notice is absent")
    if "한국산업인력공단 공고 제 2026-163 호" not in notice:
        raise ValueError("The social-worker notice number changed")
    schedule = checked_html(SCHEDULE, SCHEDULE_SHA256)
    labels = [a.get_text(" ", strip=True) for a in schedule.select("ul.mTab a")]
    if labels != ["25회 필기"]:
        raise ValueError(f"Unexpected social-worker Q-Net exam tabs: {labels!r}")
    boxes = schedule.select("#tab0 .mBox")
    if [box.select_one(".tit").get_text(" ", strip=True) for box in boxes] != [
        "원서접수", "시험", "합격자발표"
    ]:
        raise ValueError("The social-worker Q-Net schedule layout changed")
    fields = {}
    for box in boxes:
        for item in box.select(".cont"):
            label = item.select_one(".cont_tit").get_text(" ", strip=True)
            value = item.select_one(".date").get_text(" ", strip=True)
            if label in fields:
                raise ValueError(f"Duplicate Q-Net schedule field: {label}")
            fields[label] = value
    required = {
        "접수기간", "빈자리 추가접수 기간", "시험일정", "가답안발표기간",
        "의견제시기간", "합격예정자발표기간", "최종정답발표기간", "합격자발표기간",
    }
    if set(fields) != required:
        raise ValueError(f"Unexpected social-worker Q-Net fields: {set(fields) ^ required}")
    converted = {label: date_range(value) for label, value in fields.items()}
    if converted["시험일정"] != ("2027-01-16", "2027-01-16"):
        raise ValueError("The reviewed social-worker examination date changed")
    if converted["접수기간"][1] >= converted["시험일정"][0]:
        raise ValueError("Social-worker registration occurs after the exam")
    return {"raw_fields": fields, "dates": converted, "notice_url": NOTICE_URL}


def build_events(record: dict, connection: sqlite3.Connection) -> list[dict]:
    dates = record["dates"]
    events = []
    for index, (identifier, name) in enumerate(QUALIFICATIONS, start=1):
        matches = connection.execute(
            "SELECT id FROM qualification WHERE id=? AND name=? "
            "AND family='national_professional' AND COALESCE(status,'') <> '미운영'",
            (identifier, name),
        ).fetchall()
        if matches != [(identifier,)]:
            raise ValueError(f"Current social-worker catalog mapping missing: {identifier}")
        event = empty_event(f"{SOURCE_ID}:{index}", SOURCE_ID, index, name, record)
        event.update(
            source_record_id="2026-163:25:written",
            source_record_url=NOTICE_URL,
            qualification_id=identifier,
            qualification_type="국가전문자격",
            exam_title="2027년도 제25회 사회복지사 1급 국가시험 필기",
            exam_kind="국가시험",
            round_label="제25회",
            phase="written",
            phase_raw="필기",
            schedule_year="2027",
            schedule_year_basis="official_exam_date",
            registration_start=dates["접수기간"][0],
            registration_end=dates["접수기간"][1],
            online_registration_raw=record["raw_fields"]["접수기간"],
            online_registration_start=dates["접수기간"][0],
            online_registration_end=dates["접수기간"][1],
            exam_date_raw=record["raw_fields"]["시험일정"],
            exam_start=dates["시험일정"][0],
            exam_end=dates["시험일정"][1],
            result_date=dates["합격자발표기간"][0],
            result_date_end=dates["합격자발표기간"][1],
        )
        events.append(event)
    return events


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    record = official_record()
    connection = sqlite3.connect(DB)
    try:
        connection.execute("PRAGMA foreign_keys=ON")
        events = build_events(record, connection)
        captured_at = datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds")
        report = {
            "source_id": SOURCE_ID, "schedule_url": SCHEDULE_URL,
            "notice_url": NOTICE_URL, "source_modified_at": "2026-10-16",
            "retrieved_at_kst": captured_at,
            "schedule_sha256": SCHEDULE_SHA256, "notice_sha256": NOTICE_SHA256,
            "qualification_ids": [event["qualification_id"] for event in events],
            "record": record, "events": len(events), "applied": args.apply,
        }
        if args.apply:
            with connection:
                upsert_source(connection, {
                    "id": SOURCE_ID,
                    "title": "Q-Net 2027년도 제25회 사회복지사 1급 국가시험 시행계획",
                    "provider": "보건복지부, 한국산업인력공단",
                    "source_url": SCHEDULE_URL,
                    "raw_path": str(SCHEDULE.relative_to(ROOT)).replace("\\", "/"),
                    "retrieved_at_kst": captured_at,
                    "source_modified_at": "2026-10-16",
                    "sha256": SCHEDULE_SHA256,
                    "rows": 1,
                })
                connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
                connection.executemany(INSERT_EVENT, events)
        AUDIT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"qualifications": len(QUALIFICATIONS), "events": len(events),
                          "applied": args.apply}, ensure_ascii=False))
    finally:
        connection.close()


if __name__ == "__main__":
    main()
