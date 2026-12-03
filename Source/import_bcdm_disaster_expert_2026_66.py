"""Import the exact 66th disaster prevention professional certification exam."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
RAW = ROOT / "raw" / "bcdm_disaster_expert_2026_66_notice.html"
AUDIT = ROOT / "audit_bcdm_disaster_expert_2026_66.json"
SOURCE_ID = "bcdm-disaster-expert-2026-66"
URL = "https://www.bcdm.or.kr/examinfo/announce.asp?Ls_Mode=view&Ls_Page=1&Ls_UniqNum=20261105095701"
SHA256 = "487b795fa491c1708ab8f63ca7f568c54f610724732eee4721b767334889dac4"
QID = "NP:방재전문인력"


def verify() -> None:
    if hashlib.sha256(RAW.read_bytes()).hexdigest() != SHA256:
        raise ValueError("BCDM official notice snapshot changed")
    text = " ".join(BeautifulSoup(RAW.read_bytes(), "html.parser").stripped_strings)
    for marker in (
        "2026년 제66회 방재전문인력 인증시험 시행공고",
        "행정안전부공고 제 2026-1398 호",
        "2026.11.5 ( 목 ) ~ 2026.11.30 ( 월 )",
        "2026. 12. 5 ( 토 ) (13:00~15:50)",
        "2026.12.16 ( 수 )",
        "성동공업고등학교",
    ):
        if marker not in text:
            raise ValueError(f"BCDM official notice marker absent: {marker}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    verify()
    event = empty_event(
        f"{SOURCE_ID}:exam", SOURCE_ID, 1, "방재전문인력",
        {"notice_url": URL, "sha256": SHA256, "round": 66,
         "registration": "2026-11-05~2026-11-30 18:00",
         "exam": "2026-12-05 13:00~15:50", "result": "2026-12-16 10:00"},
    )
    event.update(
        source_record_id="BCDM:disaster-expert:2026:66", source_record_url=URL,
        qualification_id=QID, qualification_type="국가전문자격",
        exam_title="2026년 제66회 방재전문인력 인증시험",
        exam_kind="방재전문인력 인증시험", round_label="제66회",
        phase="written", phase_raw="인증시험",
        schedule_year="2026", schedule_year_basis="official_exam_announcement",
        registration_start="2026-11-05", registration_end="2026-11-30",
        online_registration_raw="2026-11-05~2026-11-30 18:00",
        online_registration_start="2026-11-05", online_registration_end="2026-11-30",
        exam_date_raw="2026-12-05 (토) 13:00~15:50",
        exam_start="2026-12-05", exam_end="2026-12-05", exam_start_time="13:00",
        exam_location="성동공업고등학교 (서울 중구 다산로 290)",
        result_date="2026-12-16",
    )
    report = {"source_id": SOURCE_ID, "source_url": URL, "source_sha256": SHA256,
              "qualification_id": QID, "registration_start": event["registration_start"],
              "registration_end": event["registration_end"], "exam_date": event["exam_start"],
              "result_date": event["result_date"], "applied": args.apply}
    if args.apply:
        with sqlite3.connect(DB, timeout=30) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            if connection.execute("SELECT id,name,family FROM qualification WHERE id=?", (QID,)).fetchone() != (QID, "방재전문인력", "national_professional"):
                raise ValueError("Disaster prevention qualification identity mismatch")
            with connection:
                upsert_source(connection, {
                    "id": SOURCE_ID, "title": "2026년 제66회 방재전문인력 인증시험 시행공고",
                    "provider": "행정안전부/기업재해경감협회", "source_url": URL,
                    "raw_path": str(RAW.relative_to(ROOT)).replace("\\", "/"),
                    "retrieved_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
                    "source_modified_at": "2026-11-05", "sha256": SHA256, "rows": 1,
                })
                connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
                connection.execute(INSERT_EVENT, event)
    AUDIT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
