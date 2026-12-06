"""Audit, then optionally complete exact 2026 traffic-safety exam fields.

The TS notice explicitly gives the third-period online opening date, the
seven-day online booking cutoff, and immediate CBT result availability. The
cutoff is calculated from each already-published exam day, not from a prior
year. Walk-in registration can continue until the prior day if seats remain;
that conditional rule is recorded as text, not treated as a guaranteed date.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from pypdf import PdfReader


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
PDF = ROOT / "raw/kotsa_traffic_safety_2026.pdf"
CSV = ROOT / "raw/kotsa_traffic_safety_issuance_2002_2025_20261206_child.csv"
AUDIT = ROOT / "audit_kotsa_traffic_2026_fields_20261206_child.json"
SOURCE_ID = "kotsa-traffic-safety-2026-dec"
QID = "NP:교통안전관리자"
PDF_URL = "https://lic.kotsa.or.kr/board/boardFile/download/11/1469/4458.do"
CSV_URL = "https://www.data.go.kr/data/15003928/fileData.do"
PDF_SHA256 = "98749b1a60a0aa0ffe5d99885230831dc781c12cf0b92121c7a34e232e26356c"
CSV_SHA256 = "9dd687bd0ef07af82c60ab6196385e0e5a97a86287547eaeb44f928e7e9f6d25"


def checked_bytes(path: Path, digest: str) -> bytes:
    content = path.read_bytes()
    if hashlib.sha256(content).hexdigest() != digest:
        raise ValueError(f"Pinned official source changed: {path}")
    return content


def official_evidence() -> dict:
    checked_bytes(PDF, PDF_SHA256)
    text = re.sub(r"\s+", "", "".join(p.extract_text() for p in PdfReader(PDF).pages[:3]))
    for phrase in (
        "2026년교통안전관리자자격시험안내",
        "ㅇ접수일정:접수시작일~시험일기준7일전18시까지",
        "‘26.9.21(월)10:00~",
        "‘26.9.21(월)11:00~",
        "‘26.9.21(월)14:00~",
        "‘26.9.21(월)15:00~",
        "’26.9.22(화)9:00~",
        "ㅇ합격발표:시험종료직후응시한PC에서확인가능",
    ):
        if phrase not in text:
            raise ValueError(f"Official TS PDF has changed: {phrase}")
    rows = list(csv.DictReader(checked_bytes(CSV, CSV_SHA256).decode("cp949").splitlines()))
    if not rows or rows[0]["구분"] != "2002" or rows[-1]["구분"] != "2025":
        raise ValueError("Official acquisition history differs")
    counts = {key: sum(int(row[key]) for row in rows) for key in rows[0] if key != "구분"}
    rail_2025 = int(rows[-1]["철도교통"])
    if rail_2025 <= 1000:
        raise ValueError("Official 2025 rail acquisition-issuance evidence is unexpectedly small")
    return {
        "official_schedule_url": PDF_URL,
        "official_issuance_url": CSV_URL,
        "schedule_sha256": PDF_SHA256,
        "issuance_csv_sha256": CSV_SHA256,
        "issuance_published_rows": len(rows),
        "issuance_2002_2025_published_row_sum": counts,
        "issuance_2002_2025_total": sum(counts.values()),
        "issuance_interpretation": "These are qualifications issued to people who passed the exam and met requirements. The CSV does not identify unique people across years or categories.",
        "rail_2025_after_exam_issuances": rail_2025,
        "online_opening_date": "2026-09-21",
        "walk_in_opening_date": "2026-09-22",
        "online_cutoff_rule": "시험일 기준 7일 전 18시까지",
        "result_rule": "시험 종료 직후 응시한 PC에서 확인 가능",
    }


def candidates(connection: sqlite3.Connection) -> list[dict]:
    connection.row_factory = sqlite3.Row
    rows = [dict(row) for row in connection.execute(
        "SELECT id,qualification_id,source_id,exam_start,registration_start,"
        "registration_end,result_date,raw_payload_json FROM exam_event "
        "WHERE source_id=? ORDER BY exam_start,id", (SOURCE_ID,),
    )]
    if len(rows) != 15:
        raise ValueError(f"Expected 15 saved December TS events, found {len(rows)}")
    for row in rows:
        if row["qualification_id"] != QID or not "2026-12-20" <= row["exam_start"] <= "2026-12-24":
            raise ValueError(f"Event identity/date differs: {row['id']}")
        day = date.fromisoformat(row["exam_start"])
        cutoff = (day - timedelta(days=7)).isoformat()
        for field, expected in (
            ("registration_start", "2026-09-21"),
            ("registration_end", cutoff),
            ("result_date", row["exam_start"]),
        ):
            if row[field] not in (None, expected):
                raise ValueError(f"Existing {field} conflicts: {row['id']}")
        row["verified_online_cutoff"] = cutoff
    return rows


def apply(connection: sqlite3.Connection, rows: list[dict], evidence: dict) -> None:
    with connection:
        for row in rows:
            payload = json.loads(row["raw_payload_json"])
            payload.update({
                "online_registration_opening": "2026-09-21 (regional times differ)",
                "online_registration_cutoff": row["verified_online_cutoff"] + " 18:00",
                "in_person_registration_opening": "2026-09-22 09:00",
                "in_person_last_day_rule": "Seat-dependent, up to the day before the exam",
                "result_rule": evidence["result_rule"],
                "official_schedule_url": PDF_URL,
                "official_schedule_sha256": PDF_SHA256,
            })
            connection.execute(
                "UPDATE exam_event SET registration_start=?,registration_end=?,"
                "online_registration_raw=?,online_registration_start=?,"
                "online_registration_end=?,in_person_registration_raw=?,"
                "in_person_registration_start=?,result_date=?,raw_payload_json=? "
                "WHERE id=? AND source_id=? AND qualification_id=?",
                ("2026-09-21", row["verified_online_cutoff"],
                 "2026-09-21 지역별 시작 시각 상이 ~ "
                 + row["verified_online_cutoff"] + " 18:00",
                 "2026-09-21", row["verified_online_cutoff"],
                 "2026-09-22 09:00 시작, 빈 좌석이 있으면 시험 전날까지 현장 접수 가능",
                 "2026-09-22", row["exam_start"],
                 json.dumps(payload, ensure_ascii=False, sort_keys=True),
                 row["id"], SOURCE_ID, QID),
            )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DB)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    evidence = official_evidence()
    with sqlite3.connect(args.database) as connection:
        rows = candidates(connection)
        if args.apply:
            apply(connection, rows, evidence)
    audit = {
        "checked_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "database_written": args.apply,
        "qualification_id": QID,
        "evidence": evidence,
        "event_count": len(rows),
        "events": [
            {"id": row["id"], "exam_start": row["exam_start"],
             "online_start": "2026-09-21", "online_end": row["verified_online_cutoff"],
             "result_date": row["exam_start"]}
            for row in rows
        ],
        "note": "Online dates are exact from the official schedule rule. Walk-in cutoff is seat-dependent and is not stored as an exact date. The 2025 rail issuance count is post-exam issuance evidence, not a verified unique-person total.",
    }
    AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"event_count": len(rows), "applied": args.apply,
                      "issuance_count": evidence["issuance_2002_2025_total"]},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
