"""Add the exact application window in KDIMA's December 2026 exam notice.

The 2026 annual timetable gives exam days only. Notice 1631 names the three
December 20 written exams and their shared November 9–December 8 application
window. It does not give a result date or the January practical application
dates, so those fields are deliberately left alone.

    python enrich_kdima_dental_dec2026.py
    python enrich_kdima_dental_dec2026.py --import
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
RAW = ROOT / "raw" / "kdima_dec2026_notice_1631.txt"
AUDIT = ROOT / "audit_kdima_dec2026_registration.json"
NOTICE = "https://kdima.or.kr/notice/1631"
RAW_SHA256 = "fbda19b77d0a9f12476312657ceb3ea894b7ca5b264922c04274a3e953ecd319"
SOURCE_ID = "kdima-dental-2026-winter"
QUALIFICATION_ID = "P:2015-006363"
EXAM_DAY = "2026-12-20"
REGISTRATION = ("2026-11-09", "2026-12-08")
TARGETS = (
    (f"{SOURCE_ID}:{EXAM_DAY}:3급:written", "3급 제89회"),
    (f"{SOURCE_ID}:{EXAM_DAY}:2급:written", "2급 제85회"),
    (f"{SOURCE_ID}:{EXAM_DAY}:1급:written", "1급 제29회"),
)


def verify_notice() -> None:
    raw = RAW.read_bytes()
    if hashlib.sha256(raw).hexdigest() != RAW_SHA256:
        raise ValueError("Reviewed KDIMA December notice changed")
    text = raw.decode("utf-8")
    markers = (
        "치과보험청구사 1급 29회 서술, 2급 85회 필기, 3급 89회 필기",
        "시험일자 : 2026년 12월 20일",
        "접수기간 : 11월 9일(월) ~ 12월 8일(화)",
    )
    if not all(marker in text for marker in markers):
        raise ValueError("KDIMA notice does not substantiate the three application windows")


def enrich(connection: sqlite3.Connection) -> int:
    """Verify exact event identity, then update only the three supported rows."""
    connection.row_factory = sqlite3.Row
    updates = []
    for identifier, round_label in TARGETS:
        row = connection.execute(
            "SELECT id,source_id,qualification_id,phase,round_label,exam_start,"
            "exam_end,registration_start,registration_end,source_record_url,raw_payload_json "
            "FROM exam_event WHERE id=?", (identifier,),
        ).fetchone()
        if (row is None or row["source_id"] != SOURCE_ID
                or row["qualification_id"] != QUALIFICATION_ID
                or row["phase"] != "written" or row["round_label"] != round_label
                or (row["exam_start"], row["exam_end"]) != (EXAM_DAY, EXAM_DAY)
                or (row["registration_start"], row["registration_end"])
                not in ((None, None), REGISTRATION)
                or row["source_record_url"] not in (None, NOTICE,
                                                    "https://kdima.or.kr/bbs/board.php?bo_table=notice&wr_id=1571")):
            raise ValueError(f"KDIMA December event changed: {identifier}")
        payload = json.loads(row["raw_payload_json"])
        payload["registration_notice"] = {
            "url": NOTICE,
            "raw_sha256": RAW_SHA256,
            "registration_start": REGISTRATION[0],
            "registration_end": REGISTRATION[1],
        }
        updates.append((REGISTRATION[0], REGISTRATION[1], NOTICE,
                        json.dumps(payload, ensure_ascii=False, sort_keys=True), identifier))
    with connection:
        for update in updates:
            changed = connection.execute(
                "UPDATE exam_event SET registration_start=?,registration_end=?,"
                "source_record_url=?,raw_payload_json=? WHERE id=?", update,
            ).rowcount
            if changed != 1:
                raise RuntimeError("KDIMA event disappeared during update")
    return len(updates)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DB)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    verify_notice()
    with sqlite3.connect(args.database, timeout=30) as connection:
        if args.do_import:
            count = enrich(connection)
        else:
            count = 0
            for identifier, _ in TARGETS:
                if connection.execute("SELECT id FROM exam_event WHERE id=?", (identifier,)).fetchone() is None:
                    raise ValueError(f"KDIMA December event missing: {identifier}")
    AUDIT.write_text(json.dumps({
        "checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "official_notice": NOTICE,
        "raw_path": str(RAW.relative_to(ROOT)).replace("\\", "/"),
        "raw_sha256": RAW_SHA256,
        "exam_date": EXAM_DAY,
        "registration": list(REGISTRATION),
        "event_ids": [identifier for identifier, _ in TARGETS],
        "updated": count,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"verified": len(TARGETS), "updated": count}, ensure_ascii=False))


if __name__ == "__main__":
    main()
