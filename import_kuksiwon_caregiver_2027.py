"""Import the announced January and February 2027 caregiver exam windows.

The National Health Personnel Licensing Examination Board announces a month
window and then center-specific exam days. The two rows below are *windows*,
not an assertion that every center offers every date in the interval.

    python import_kuksiwon_caregiver_2027.py
    python import_kuksiwon_caregiver_2027.py --apply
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

import olefile

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
HWP = ROOT / "raw" / "kuksiwon_2027_caregiver_jan_feb.hwp"
AUDIT = ROOT / "audit_kuksiwon_caregiver_2027.json"
SOURCE_ID = "kuksiwon-2027-caregiver-windows"
SOURCE_URL = (
    "https://www.kuksiwon.or.kr/notice/brd/m_51/view.do?"
    "etc1=35&itm_seq_1=1&seq=4016"
)
HWP_URL = (
    "https://www.kuksiwon.or.kr/notice/brd/m_51/down.do?"
    "brd_id=NOTICE&seq=4016&data_tp=A&file_seq=1"
)
HWP_SHA256 = "fe0ebbf563a7f0a0f4af270cbde8afb73ffe07b5198406bd2a565370ee933b16"
NAME = "요양보호사"
QUALIFICATION_ID = "NP:요양보호사"
PROVIDER = "한국보건의료인국가시험원"

# The date strings are taken from the HWP's opening schedule table. Each
# interval is checked against the pinned official HWP before any DB write.
WINDOWS = (
    ("1월", "2027.1.18.(월) ~2027.1.28.(목)", "2027-01-18", "2027-01-28"),
    ("2월", "2027.2.1.(월) ~2027.2.25.(목)", "2027-02-01", "2027-02-25"),
)


def official_record() -> dict:
    digest = hashlib.sha256(HWP.read_bytes()).hexdigest()
    if digest != HWP_SHA256:
        raise ValueError("The official caregiver HWP differs from the reviewed notice")
    with olefile.OleFileIO(HWP) as document:
        preview = document.openstream("PrvText").read().decode("utf-16le")
    if "2027년도 요양보호사 자격시험 1~2월 시험" not in preview:
        raise ValueError("The pinned file is not the 2027 caregiver schedule")
    compact = re.sub(r"\s+", "", preview)
    for month, raw, start, end in WINDOWS:
        if f"<{month[0]}><{re.sub(r'\s+', '', raw)}>" not in compact:
            raise ValueError(f"The official {month} exam window changed")
        if start >= end:
            raise ValueError(f"Invalid {month} exam interval")
    return {
        "notice": "한국보건의료인국가시험원 공고 제2026-128호",
        "source_url": SOURCE_URL,
        "hwp_url": HWP_URL,
        "hwp_sha256": digest,
        "windows": [
            {"month": month, "exam_date_raw": raw,
             "exam_start": start, "exam_end": end}
            for month, raw, start, end in WINDOWS
        ],
        "caveat": "시험센터별 실제 시험일이 다르며 접수 현황에 따라 변동될 수 있음",
    }


def build_events(record: dict) -> list[dict]:
    events = []
    for index, window in enumerate(record["windows"], start=1):
        event = empty_event(f"{SOURCE_ID}:{index}", SOURCE_ID, index, NAME,
                            {**record, "window": window})
        event.update(
            source_record_id=f"2026-128:{window['month']}",
            source_record_url=SOURCE_URL,
            qualification_id=QUALIFICATION_ID,
            qualification_type="국가전문자격",
            exam_title=f"2027년 요양보호사 {window['month']} 시험기간 (센터별 날짜 상이)",
            exam_kind="국가시험",
            round_label=window["month"],
            phase="unspecified",
            phase_raw="컴퓨터시험",
            schedule_year="2027",
            schedule_year_basis="official_exam_date",
            exam_date_raw=window["exam_date_raw"],
            exam_start=window["exam_start"],
            exam_end=window["exam_end"],
        )
        events.append(event)
    return events


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    record = official_record()
    events = build_events(record)
    connection = sqlite3.connect(DB)
    try:
        connection.execute("PRAGMA foreign_keys=ON")
        matching = connection.execute(
            "SELECT id FROM qualification WHERE id=? AND name=? "
            "AND family='national_professional' AND managing_body=? "
            "AND COALESCE(status,'') <> '미운영'",
            (QUALIFICATION_ID, NAME, PROVIDER),
        ).fetchall()
        if matching != [(QUALIFICATION_ID,)]:
            raise ValueError("No unique current caregiver qualification was found")
        captured_at = datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds")
        report = {**record, "qualification_id": QUALIFICATION_ID,
                  "candidate_events": len(events), "applied": args.apply,
                  "retrieved_at_kst": captured_at}
        if args.apply:
            with connection:
                upsert_source(connection, {
                    "id": SOURCE_ID,
                    "title": "국시원 2027년도 요양보호사 1~2월 시험 세부일정",
                    "provider": PROVIDER,
                    "source_url": SOURCE_URL,
                    "raw_path": str(HWP.relative_to(ROOT)).replace("\\", "/"),
                    "retrieved_at_kst": captured_at,
                    "source_modified_at": "2026-11-06",
                    "sha256": HWP_SHA256,
                    "rows": len(events),
                })
                connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
                connection.executemany(INSERT_EVENT, events)
        AUDIT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                         encoding="utf-8")
        print(json.dumps({"candidate_events": len(events),
                          "applied": args.apply}, ensure_ascii=False))
    finally:
        connection.close()


if __name__ == "__main__":
    main()
