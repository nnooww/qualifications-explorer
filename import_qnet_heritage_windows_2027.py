"""Assign Q-Net's published 2027 exam *windows* to 24 heritage crafts.

These are round-level preliminary windows, not the exact exam day for each
craft. The frontend must label schedule_year_basis=official_preannouncement_window
as a window and must not call exam_start the craft's confirmed exam date.

    python import_qnet_heritage_windows_2027.py
    python import_qnet_heritage_windows_2027.py --apply
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import fitz

from build_exam_events import INSERT_EVENT, empty_event, upsert_source
from import_qnet_professional_preplan_2027 import (
    HWP, HWP_SHA, HTML, HTML_SHA, NOTICE as GENERAL_NOTICE, interval, source_rows,
)


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
PDF = ROOT / "raw/qnet_2027_heritage_functionary_preliminary.pdf"
PDF_SHA = "0bd189cd76dfe91611bb7a26955f92823f96278a61c012162d2a3c6b4deebd80"
PDF_NOTICE = "https://www.q-net.or.kr/man004.do?ARTL_SEQ=5278924&BOARD_ID=Q001&gId=43&gSite=L&id=man00402"
SOURCE_ID = "qnet-2027-heritage-craft-windows"
AUDIT = ROOT / "audit_qnet_heritage_windows_2027.json"
FIRST_CRAFTS = (
    "대목수", "소목수", "가공석공", "쌓기석공", "드잡이공", "번와와공",
    "제작와공", "한식미장공", "목조각공", "석조각공", "조경공", "세척공",
    "훈증공", "식물보호공", "실측설계사보", "온돌공", "철물공", "박제및표본제작공",
)
SECOND_CRAFTS = ("도금공", "모사공", "보존처리공", "칠공", "표구공", "화공")


def verified_sources() -> list[tuple[int, list[str]]]:
    if hashlib.sha256(PDF.read_bytes()).hexdigest() != PDF_SHA:
        raise ValueError("The 2027 Q-Net craft-to-round PDF changed")
    with fitz.open(PDF) as document:
        if len(document) != 1 or document[0].get_text().strip():
            raise ValueError("The scanned Q-Net craft-to-round PDF structure changed")
    # source_rows() pins both the HWP and its HTML rendering to the reviewed SHA.
    rows = source_rows()["국가유산수리기능자"]
    if len(rows) != 2 or [r[2] for _, r in rows] != [
        "국가유산수리기능자 (1회차)", "국가유산수리기능자 (2회차)"
    ]:
        raise ValueError("The 2027 Q-Net heritage rows changed")
    expected = [
        (("2027-02-15", "2027-02-19"), ("2027-04-10", "2027-04-20"), "2027-05-26"),
        (("2027-05-10", "2027-05-15"), ("2027-06-24", "2027-07-08"), "2027-08-18"),
    ]
    for (_, row), (registration, examination, result) in zip(rows, expected):
        if (interval(row[3]), interval(row[5]), interval(row[6])[0]) != (
                registration, examination, result):
            raise ValueError(f"The Q-Net 2027 heritage dates changed: {row!r}")
    return rows


def build_events(connection: sqlite3.Connection, rows: list[tuple[int, list[str]]]) -> list[dict]:
    output = []
    for round_number, ((source_row, row), crafts) in enumerate(zip(
            rows, (FIRST_CRAFTS, SECOND_CRAFTS)), start=1):
        registration = interval(row[3])
        exam = interval(row[5])
        result = interval(row[6])
        assert registration and exam and result
        for craft in crafts:
            name = f"국가유산수리기능자({craft})"
            found = connection.execute(
                "SELECT id FROM qualification WHERE name=? AND family='national_professional' "
                "AND id LIKE 'QN:S:%' AND status IS NULL", (name,),
            ).fetchall()
            if len(found) != 1:
                raise ValueError(f"No unique current Q-Net heritage craft: {name}: {found}")
            identifier = found[0][0]
            qnet = connection.execute(
                "SELECT qnet_code FROM qnet_catalog_map WHERE qualification_id=?",
                (identifier,),
            ).fetchall()
            if len(qnet) != 1:
                raise ValueError(f"Q-Net code mapping changed: {name}: {qnet}")
            index = len(output) + 1
            payload = {
                "general_notice_url": GENERAL_NOTICE, "general_hwp_sha256": HWP_SHA,
                "craft_notice_url": PDF_NOTICE, "craft_pdf_sha256": PDF_SHA,
                "source_table_row": source_row, "source_cells": row,
                "round": round_number, "craft": craft,
                "preliminary_window_only": True,
                "exact_craft_exam_day_published": False,
            }
            event = empty_event(f"{SOURCE_ID}:{identifier}", SOURCE_ID, index,
                                name, payload)
            event.update(
                source_record_id=f"Q-Net:2026-192:heritage:{round_number}:{qnet[0][0]}",
                source_record_url=GENERAL_NOTICE,
                qualification_id=identifier, qualification_code=qnet[0][0],
                qualification_type="국가전문자격",
                exam_title=f"2027년 {name} 제{round_number}회 사전공고 시험 기간",
                exam_kind="종목별 시험일 미공개, 사전공고 시험 기간",
                round_label=f"제{round_number}회, {craft}, 정확한 시험일 미공개",
                phase="practical_or_oral", phase_raw="실기 및 면접 시험 기간",
                schedule_year="2027",
                schedule_year_basis="official_preannouncement_window",
                registration_start=registration[0], registration_end=registration[1],
                exam_date_raw=f"{row[5]} (종목별 날짜 미공개)",
                exam_start=exam[0], exam_end=exam[1],
                result_date=result[0],
            )
            output.append(event)
    if (len(output) != 24 or len({e["qualification_id"] for e in output}) != 24
            or len({e["id"] for e in output}) != 24):
        raise ValueError("Expected one 2027 preliminary window per heritage craft")
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    rows = verified_sources()
    with sqlite3.connect(DB, timeout=30) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        events = build_events(connection, rows)
        captured_at = datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds")
        report = {
            "checked_at_kst": captured_at, "source_id": SOURCE_ID,
            "general_notice_url": GENERAL_NOTICE,
            "general_hwp_path": str(HWP.relative_to(ROOT)).replace("\\", "/"),
            "general_hwp_sha256": HWP_SHA,
            "general_html_sha256": HTML_SHA,
            "craft_notice_url": PDF_NOTICE,
            "craft_pdf_path": str(PDF.relative_to(ROOT)).replace("\\", "/"),
            "craft_pdf_sha256": PDF_SHA,
            "first_round_crafts": list(FIRST_CRAFTS),
            "second_round_crafts": list(SECOND_CRAFTS),
            "first_round_window": [events[0]["exam_start"], events[0]["exam_end"]],
            "second_round_window": [events[-1]["exam_start"], events[-1]["exam_end"]],
            "event_count": len(events),
            "warning": "Exact date for each craft has not been published. Display the range as a preliminary exam window, never as a confirmed next exam day.",
            "applied": args.apply,
        }
        if args.apply:
            with connection:
                upsert_source(connection, {
                    "id": SOURCE_ID,
                    "title": "Q-Net 2027년 국가유산수리기능자 종목별 사전공고 시험 기간",
                    "provider": "한국산업인력공단",
                    "source_url": GENERAL_NOTICE,
                    "raw_path": report["general_hwp_path"],
                    "retrieved_at_kst": captured_at,
                    "source_modified_at": "2026-11-27", "sha256": HWP_SHA,
                    "rows": 2,
                })
                connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
                connection.executemany(INSERT_EVENT, events)
        AUDIT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"event_count": len(events), "round_1": len(FIRST_CRAFTS),
                          "round_2": len(SECOND_CRAFTS), "applied": args.apply}, ensure_ascii=False))


if __name__ == "__main__":
    main()
