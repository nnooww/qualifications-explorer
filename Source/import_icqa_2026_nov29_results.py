"""Audit/import two existing ICQA 1급 practical exams with pending results."""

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
AUDIT = ROOT / "audit_icqa_2026_nov29_results.json"
SOURCE_ID = "icqa-2026-nov29-results"
REG_URL = "https://www.icqa.or.kr/cn/board/notice/644"
EXAM_URL = "https://www.icqa.or.kr/cn/board/notice/648"
REG_RAW = "raw/icqa_2026_nov29_registration_20261206.html"
EXAM_RAW = "raw/icqa_2026_nov29_exam_notice_20261206.html"
REG_SHA256 = "de9be9ed5d2b2c4d6ed5d4d423cdc7ae8bf738e95dd8dba628348bd5c3eee1be"
EXAM_SHA256 = "b37de10d90f337c9d9e66d6b2f6dce8344421c99429b9c49ddd37606d89cdd9b"
KST = timezone(timedelta(hours=9))
SPECS = {
    "P:2008-0212": {
        "name": "네트워크관리사", "pqi_id": 351, "pqi_slug": "network_1",
        "pqi_sha256": "7c858011478a1f634c2f37c4f415a547a7bb1e5873b48d39e3d471b9e1469610",
        "grade": "1급", "pqi_2025_grade_acquired": 67,
        "qualification_type": "등록민간자격",
        "eligibility_note": "2025 PQI 2급(공인) 한 등급 취득자 5,376명으로 자격 단위 1,000명 초과 확인; 이 이벤트는 별도 1급(등록) 시험",
    },
    "P:2008-0213": {
        "name": "PC정비사", "pqi_id": 352, "pqi_slug": "pc_1",
        "pqi_sha256": "89aa84bde3c16e10340d7cc9d1cb8a9a8aba77a3679a56c4ff3dece4301a619e",
        "grade": "1급(공인)", "pqi_2025_grade_acquired": 198,
        "qualification_type": "공인민간자격",
        "eligibility_note": "기존 IT 자격에만 회차 보강; PQI 2025 전체 취득 834명, 누적 고유 취득자 1,000명 초과 미확인",
    },
}


def checked_html(path: str, expected_sha: str) -> BeautifulSoup:
    raw = (ROOT / path).read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected_sha:
        raise ValueError(f"Official raw SHA-256 changed: {path}")
    return BeautifulSoup(raw.decode("utf-8"), "html.parser")


def official_notice_evidence() -> dict:
    registration = checked_html(REG_RAW, REG_SHA256).get_text(" ", strip=True)
    exam = checked_html(EXAM_RAW, EXAM_SHA256).get_text(" ", strip=True)
    registration = re.sub(r"\s+", " ", registration)
    exam = re.sub(r"\s+", " ", exam)
    required_both = ("2026년", "네트워크관리사 1급 실기", "PC정비사 1급 실기",
                     "11월 29일", "12월 8일")
    if not all(term in registration and term in exam for term in required_both):
        raise ValueError("ICQA announcement identity, exam, or result changed")
    if not re.search(r"접수 및 결제기간\s*:\s*26년 10월 27일\s*\(화\)\s*9시\s*~\s*26년 10월 30일\s*\(금\)\s*23시 59분", registration):
        raise ValueError("ICQA registration dates changed")
    if not re.search(r"합격자발표\s*:\s*26년 12월 8일 화요일, 오전 09시", registration):
        raise ValueError("ICQA registration notice result day changed")
    if not re.search(r"합격자 발표\s*:\s*12월 8일 화요일, 오전 09시", exam):
        raise ValueError("ICQA exam notice result day changed")
    if "26년 11월 29일 일요일" not in exam:
        raise ValueError("ICQA exam day changed")
    return {"registration_start": "2026-10-27",
            "registration_end": "2026-10-30",
            "exam_start": "2026-11-29", "result_date": "2026-12-08",
            "result_time": "09:00"}


def pqi_evidence() -> dict:
    evidence = {}
    for qid, spec in SPECS.items():
        path = f"raw/icqa_{spec['pqi_slug']}_pqi_20261206.html"
        soup = checked_html(path, spec["pqi_sha256"])
        text = soup.get_text(" ", strip=True)
        if not all(term in text for term in (spec["name"],
                                            "(사)한국정보통신자격협회", qid[2:])):
            raise ValueError(f"ICQA PQI issuer/registration changed: {qid}")
        matches = []
        for tr in soup.find_all("tr"):
            cells = [td.get_text(" ", strip=True) for td in tr.find_all(["td", "th"])]
            if len(cells) >= 7 and cells[:2] == ["2025", spec["grade"]]:
                matches.append(cells)
        if len(matches) != 1 or int(matches[0][5].replace(",", "")) != spec["pqi_2025_grade_acquired"]:
            raise ValueError(f"ICQA PQI grade-year evidence changed: {qid}")
        if qid == "P:2008-0212":
            network_2 = [
                [td.get_text(" ", strip=True) for td in tr.find_all(["td", "th"])]
                for tr in soup.find_all("tr")
            ]
            if not any(len(row) >= 6 and row[:2] == ["2025", "2급(공인)"]
                       and int(row[5].replace(",", "")) == 5376 for row in network_2):
                raise ValueError("ICQA network qualification threshold evidence changed")
        evidence[qid] = {
            "url": f"https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId={spec['pqi_id']}",
            "raw": path, "sha256": spec["pqi_sha256"],
            "registration_number": qid[2:], "issuer": "(사)한국정보통신자격협회",
            "exam_grade": spec["grade"],
            "2025_exam_grade_acquired": spec["pqi_2025_grade_acquired"],
            "eligibility_note": spec["eligibility_note"],
        }
    return evidence


def build_events() -> tuple[list[dict], dict]:
    dates = official_notice_evidence()
    pqi = pqi_evidence()
    events = []
    for number, (qid, spec) in enumerate(SPECS.items(), 1):
        event = empty_event(f"{SOURCE_ID}:{qid}", SOURCE_ID, number,
                            spec["name"], {"grade": "1급", **dates})
        event.update(
            source_record_id=f"2026:2:1급:실기:{qid}",
            source_record_url=EXAM_URL,
            qualification_id=qid,
            qualification_type=spec["qualification_type"],
            exam_title=f"2026년 제2회 {spec['name']} 1급 실기",
            exam_kind="정기시험", round_label="제2회 1급",
            phase="practical", phase_raw="실기",
            schedule_year="2026", schedule_year_basis="official_issuer_notice",
            registration_start=dates["registration_start"],
            registration_end=dates["registration_end"],
            exam_date_raw="26년 11월 29일 일요일",
            exam_start=dates["exam_start"], exam_end=dates["exam_start"],
            result_date=dates["result_date"],
        )
        events.append(event)
    return events, pqi


def verify_catalog(connection: sqlite3.Connection, events: list[dict]) -> None:
    for qid, spec in SPECS.items():
        identity = connection.execute(
            "SELECT name,family,managing_body,status,registration_number "
            "FROM qualification WHERE id=?", (qid,)).fetchone()
        if identity != (spec["name"], "private", "(사)한국정보통신자격협회",
                        "등록완료", qid[2:]):
            raise ValueError(f"Existing ICQA qualification identity changed: {qid}")
    for event in events:
        duplicate = connection.execute(
            "SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=? "
            "AND phase='practical' AND source_id<>? LIMIT 1",
            (event["qualification_id"], event["exam_start"], SOURCE_ID)).fetchone()
        if duplicate:
            raise ValueError(f"ICQA Nov 29 practical already saved elsewhere: {duplicate[0]}")


def import_events(connection: sqlite3.Connection, events: list[dict]) -> None:
    verify_catalog(connection, events)
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID, "title": "ICQA 2026년 제2회 1급 실기시험 결과 발표",
            "provider": "(사)한국정보통신자격협회", "source_url": EXAM_URL,
            "raw_path": EXAM_RAW,
            "retrieved_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
            "source_modified_at": "2026-11-23", "sha256": EXAM_SHA256,
            "rows": len(events),
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, events)
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("ICQA Nov 29 import violates catalog foreign keys")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DATABASE)
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    events, pqi = build_events()
    with sqlite3.connect(args.database, timeout=60) as connection:
        verify_catalog(connection, events)
        if args.do_import:
            import_events(connection, events)
    audit = {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "official_registration_notice": {"url": REG_URL, "raw": REG_RAW,
                                         "sha256": REG_SHA256},
        "official_exam_notice": {"url": EXAM_URL, "raw": EXAM_RAW,
                                  "sha256": EXAM_SHA256},
        "pqi_identity_and_acquisition": pqi,
        "existing_qualification_only": True,
        "excluded_same_notice": "P:2008-0214 인터넷보안전문가: PQI 2025 전체 취득 32명, 사용자 우선순위 외",
        "events": [{key: event[key] for key in
                    ("id", "qualification_id", "round_label", "phase",
                     "registration_start", "registration_end", "exam_start",
                     "result_date", "source_record_url")}
                   for event in events],
        "import_applied": args.do_import,
    }
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n",
                                 encoding="utf-8")
    print(json.dumps({"events": len(events), "import_applied": args.do_import}))


if __name__ == "__main__":
    main()
