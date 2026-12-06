"""Audit exact 2026 boat-licence booking/result fields; --apply is opt-in.

The live KCG booking page gives a same-day cutoff for written and practical
exams. Its written-exam guide gives immediate paper-exam result publication.
The annual PDF's "2 months before" start rule is deliberately not converted
to a date because it does not define calendar months versus 60 days.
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
DB = ROOT / "catalog.sqlite3"
AUDIT = ROOT / "audit_kcg_boat_2026_fields_20261206_child.json"
RAW = ROOT / "raw"
QID = "NP:동력수상레저기구조종면허"
SOURCE_ID = "kcg-boat-licence-2026-dec"
PDF_URL = "https://boat.kcg.go.kr/home/downloadfile.do?fname=26%EB%85%84%20%EC%A1%B0%EC%A2%85%EB%A9%B4%ED%97%88%EC%8B%9C%ED%96%89%20%EA%B3%B5%EA%B3%A0%EB%AC%B8.pdf&fid=8609"
BOOKING_URL = "https://boat.kcg.go.kr/home/lcnsExpr/exprSchdulRcpt/exprRcpt1.do"
WRITTEN_URL = "https://boat.kcg.go.kr/home/lcnsExpr/lcnsExprGdnc/infoView10.do"
ACQUISITION_URL = "https://www.kcg.go.kr/kcg/na/ntt/selectNttInfo.do?mi=2799&nttSn=9143"
PINNED = {
    "kcg_boat_license_2026_notice.pdf": "56d41005bf12750d2dfa2f6e279993bbb04c3ee996efb9467888693c01aa9439",
    "kcg_boat_live_booking_20261206_child.html": "2878661a7590a37ec43bb8a18d42bfecdd71337f8fcb5cd958f354d6f9a6e817",
    "kcg_boat_live_written_20261206_child.html": "99c9d0902c087742d84bfcf14de3e87f315e644d363bf0da7273ced24dfe4889",
    "kcg_boat_acquirers_2018_press_20261206_child.html": "e4029c3b0fc49597f35df0026953aca891cba7c94b54b5baa40e642d5acf0f4e",
}


def pinned(name: str) -> bytes:
    raw = (RAW / name).read_bytes()
    if hashlib.sha256(raw).hexdigest() != PINNED[name]:
        raise ValueError(f"Official source snapshot changed: {name}")
    return raw


def source_evidence() -> dict:
    pdf = pinned("kcg_boat_license_2026_notice.pdf")
    if not pdf.startswith(b"%PDF"):
        raise ValueError("Annual KCG notice is not a PDF")
    pdf_text = re.sub(r"\s+", "", PdfReader(RAW / "kcg_boat_license_2026_notice.pdf").pages[0].extract_text())
    for phrase in ("2026년동력수상레저기구조종면허시험시행공고",
                   "각시험일2개월전부터", "월1회종이필기시험실시",
                   "충북(충주)", "경남(합천)"):
        if phrase not in pdf_text:
            raise ValueError(f"Annual KCG notice wording differs: {phrase}")
    booking = " ".join(BeautifulSoup(pinned("kcg_boat_live_booking_20261206_child.html"),
                                     "html.parser").stripped_strings)
    written = " ".join(BeautifulSoup(pinned("kcg_boat_live_written_20261206_child.html"),
                                     "html.parser").stripped_strings)
    press = " ".join(BeautifulSoup(pinned("kcg_boat_acquirers_2018_press_20261206_child.html"),
                                   "html.parser").stripped_strings)
    for exact in (
        "필기시험 응시접수, 일시변경 및 취소는 필기시험 당일 30분 전까지 가능합니다.",
        "실기시험 응시접수, 일시변경 및 취소는 실기시험 당일 30분 전까지 가능합니다.",
    ):
        if exact not in booking:
            raise ValueError(f"Live booking rule changed: {exact}")
    if "종이 필기시험(시험 종료 즉시 시험답안지 채점 후 합격 여부 발표)" not in written:
        raise ValueError("Paper written result rule changed")
    if "2018년 한 해 동안 21,241" not in press or "조종면허를 취득했다" not in press:
        raise ValueError("KCG acquisition evidence changed")
    return {
        "official_notice_url": PDF_URL,
        "official_booking_url": BOOKING_URL,
        "official_written_guide_url": WRITTEN_URL,
        "official_acquisition_press_url": ACQUISITION_URL,
        "raw_sha256": PINNED,
        "acquisition_evidence": "해경 공식 보도자료: 2018년 신규 취득자 21,241명; 누적 1,000명 초과는 이 단년도 수치만으로 충족",
        "registration_end_rule": "필기·실기 시험 당일 30분 전까지",
        "paper_written_result_rule": "종이 필기시험 종료 즉시 합격 여부 발표",
        "special_written_identification": "2026 공고는 충북(충주)·경남(합천)을 포함한 내륙 4개 시험장에서 월 1회 종이 필기시험을 실시한다고 명시",
        "registration_start_note": "공고의 '각 시험일 2개월 전부터'는 60일 전인지 달력상 두 달 전인지 확인되지 않아 날짜로 저장하지 않음",
        "practical_result_note": "실기 합격 발표의 정확한 날짜는 공식 안내에서 찾지 못함",
    }


def candidates(connection: sqlite3.Connection) -> list[dict]:
    connection.row_factory = sqlite3.Row
    rows = [dict(row) for row in connection.execute(
        "SELECT id,source_id,qualification_id,source_record_url,phase,phase_raw,exam_title,"
        "exam_start,registration_start,registration_end,result_date,raw_payload_json "
        "FROM exam_event WHERE source_id=? AND exam_start>='2026-12-06' "
        "ORDER BY exam_start,id", (SOURCE_ID,),
    )]
    if len(rows) != 38:
        raise ValueError(f"Expected 38 upcoming KCG events, found {len(rows)}")
    practical = written = 0
    for row in rows:
        if row["qualification_id"] != QID or row["source_record_url"] != PDF_URL:
            raise ValueError(f"Qualification or source differs: {row['id']}")
        if row["phase"] == "practical":
            if row["phase_raw"] not in {"일반조종 실기", "요트조종 실기"}:
                raise ValueError(f"Practical subtype differs: {row['id']}")
            practical += 1
        elif row["phase"] == "written":
            if row["phase_raw"] != "특별 필기":
                raise ValueError(f"Written subtype differs: {row['id']}")
            written += 1
        else:
            raise ValueError(f"Unexpected phase: {row['id']}")
        if not row["id"].endswith(":" + row["exam_start"]):
            raise ValueError(f"Event date/id differs: {row['id']}")
        payload = json.loads(row["raw_payload_json"])
        if payload.get("source_pdf") != PDF_URL or payload.get("sha256") != PINNED["kcg_boat_license_2026_notice.pdf"]:
            raise ValueError(f"Underlying notice differs: {row['id']}")
        if row["registration_start"] is not None:
            raise ValueError(f"Registration start already exists: {row['id']}")
        if row["registration_end"] not in (None, row["exam_start"]):
            raise ValueError(f"Registration end conflicts: {row['id']}")
        expected_result = row["exam_start"] if row["phase"] == "written" else None
        if row["result_date"] not in (None, expected_result):
            raise ValueError(f"Result date conflicts: {row['id']}")
    if (practical, written) != (36, 2):
        raise ValueError(f"Subtype counts differ: {practical} practical, {written} written")
    paper_pairs = {(row["exam_start"], json.loads(row["raw_payload_json"]).get("site"))
                   for row in rows if row["phase"] == "written"}
    if paper_pairs != {("2026-12-07", "충북(충주)"), ("2026-12-20", "경남(합천)")}:
        raise ValueError(f"Special paper exam sites/dates differ: {paper_pairs}")
    return rows


def apply(connection: sqlite3.Connection, rows: list[dict]) -> None:
    with connection:
        for row in rows:
            payload = json.loads(row["raw_payload_json"])
            payload.update({
                "current_booking_rule": "시험 당일 30분 전까지",
                "current_booking_source": BOOKING_URL,
                "registration_start_uncertainty": "2개월 전 시작 규칙의 계산 기준 불명확",
            })
            result = row["exam_start"] if row["phase"] == "written" else None
            if result:
                payload.update({
                    "current_paper_result_rule": "시험 종료 즉시 합격 여부 발표",
                    "current_paper_result_source": WRITTEN_URL,
                })
            connection.execute(
                "UPDATE exam_event SET registration_end=?,online_registration_raw=?,"
                "online_registration_end=?,result_date=?,raw_payload_json=? "
                "WHERE id=? AND source_id=? AND qualification_id=?",
                (row["exam_start"], "시험 당일 30분 전까지", row["exam_start"],
                 result, json.dumps(payload, ensure_ascii=False, sort_keys=True),
                 row["id"], SOURCE_ID, QID),
            )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DB)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    evidence = source_evidence()
    with sqlite3.connect(args.database) as connection:
        rows = candidates(connection)
        if args.apply:
            apply(connection, rows)
    audit = {
        "checked_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "database_written": args.apply,
        "qualification_id": QID,
        "event_count": len(rows),
        "practical_count": 36,
        "special_written_count": 2,
        "evidence": evidence,
        "events": [{"id": row["id"], "phase": row["phase"], "exam_start": row["exam_start"],
                    "registration_end": row["exam_start"],
                    "result_date": row["exam_start"] if row["phase"] == "written" else None}
                   for row in rows],
    }
    AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"events": len(rows), "written_results": 2, "applied": args.apply},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
