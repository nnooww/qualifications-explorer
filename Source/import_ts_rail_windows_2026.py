"""Import TS's published railway practical-exam windows overlapping 2026-11-25.

The reviewed HWP is authored by the Korea Transportation Safety Authority.
Its public TS licence portal blocked automated access, so a publisher-hosted
byte snapshot is retained with explicit provenance. These are exam *windows*;
each applicant's assigned day and seat must be checked with TS.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import struct
import zlib
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import olefile

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
HWP = ROOT / "raw" / "ts_rail_2026_amended.hwp"
AUDIT = ROOT / "audit_ts_rail_windows_2026.json"
SOURCE_ID = "ts-rail-2026-amended-windows"
OFFICIAL_PORTAL = "https://lic.kotsa.or.kr/railroad/"
MIRROR_NOTICE = "https://crownbook.co.kr/bbs/board.php?bo_table=s31&me_id=2010&page=1&wr_id=668"
MIRROR_HWP = "https://crownbook.co.kr/bbs/download.php?bo_table=s31&me_id=2010&no=0&page=1&wr_id=668"
HWP_SHA256 = "dbe7ab70fb27ff13feab14d797201a68af2a1b4e2a6eb3cea29688c615e970e7"

ROWS = (
    {"round": 7, "name": "철도차량운전면허", "phase": "practical",
     "scope": "제2종 전기차량, 노면전차", "registration_start": "2026-10-19",
     "registration_end": "2026-10-20", "exam_start": "2026-10-28", "exam_end": "2026-12-13"},
    {"round": 8, "name": "철도차량운전면허", "phase": "practical",
     "scope": "디젤차량, 철도장비, 고속철도차량", "registration_start": "2026-11-16",
     "registration_end": "2026-11-17", "exam_start": "2026-11-25", "exam_end": "2026-12-27"},
    {"round": 8, "name": "철도교통관제사", "phase": "practical",
     "scope": "철도관제, 도시철도관제", "registration_start": "2026-11-16",
     "registration_end": "2026-11-17", "exam_start": "2026-11-25", "exam_end": "2026-12-27"},
)


def hwp_paragraphs() -> str:
    if hashlib.sha256(HWP.read_bytes()).hexdigest() != HWP_SHA256:
        raise ValueError("TS-authored HWP snapshot changed")
    with olefile.OleFileIO(HWP) as document:
        preview = document.openstream("PrvText").read().decode("utf-16le")
        if "2026년도 철도종사자 자격시험 시행계획 공고(변경)" not in preview:
            raise ValueError("Unexpected TS rail notice title")
        section = zlib.decompress(document.openstream("BodyText/Section0").read(), -15)
    cursor, paragraphs = 0, []
    while cursor + 4 <= len(section):
        header = struct.unpack_from("<I", section, cursor)[0]
        cursor += 4
        tag, size = header & 1023, (header >> 20) & 4095
        if size == 4095:
            size = struct.unpack_from("<I", section, cursor)[0]
            cursor += 4
        payload = section[cursor:cursor + size]
        cursor += size
        if tag == 67:
            paragraphs.append(payload.decode("utf-16le", errors="ignore"))
    return "\n".join(paragraphs)


def verified_notice() -> None:
    content = hwp_paragraphs()
    if "한 국 교 통 안 전 공 단 이 사 장" not in content:
        raise ValueError("Issuer signature absent from HWP")
    start = content.index("제7차")
    end = content.index("* 기능 및 실기 시험일정")
    calendar = re.sub(r"\s+", "", content[start:end])
    for expected in (
        "제7차10/6~710/1510:00,13:30제2종10/19~2010/28~12/13제2종,노면전차",
        "제8차11/2~311/1210:00디젤,장비11/16~1711/25~12/27디젤,장비",
        "고속,철도관제,도시철도관제11/1213:30고속,철도관제,도시철도관제",
    ):
        if expected not in calendar:
            raise ValueError(f"TS rail calendar changed: {expected}")
    if "*기능및실기시험일정은필기및학과시험합격인원" not in re.sub(r"\s+", "", content):
        raise ValueError("TS change caveat absent")


def make_events() -> list[dict]:
    events = []
    for number, row in enumerate(ROWS, 1):
        name, round_no = row["name"], row["round"]
        event = empty_event(
            f"{SOURCE_ID}:{round_no}:{name}", SOURCE_ID, number, name,
            {"official_portal": OFFICIAL_PORTAL, "mirror_notice": MIRROR_NOTICE,
             "mirror_hwp": MIRROR_HWP, "hwp_sha256": HWP_SHA256, **row,
             "date_kind": "exam_window_not_individual_appointment"},
        )
        event.update(
            source_record_id=f"TS:rail:2026:{round_no}:{name}",
            source_record_url=OFFICIAL_PORTAL,
            qualification_id=f"NP:{name}", qualification_type="국가전문자격",
            exam_title=f"2026년 제{round_no}차 {name} {row['scope']} 시험기간 (개인별 날짜 상이)",
            exam_kind="철도종사자 국가자격시험",
            round_label=f"제{round_no}차, {row['scope']}",
            phase=row["phase"], phase_raw="기능시험" if name == "철도차량운전면허" else "실기시험",
            schedule_year="2026", schedule_year_basis="official_exam_window",
            registration_start=row["registration_start"],
            registration_end=row["registration_end"],
            online_registration_raw=f"{row['registration_start']}~{row['registration_end']} (09:00~18:00)",
            online_registration_start=row["registration_start"],
            online_registration_end=row["registration_end"],
            exam_date_raw=f"{row['exam_start']}~{row['exam_end']} (개인별 시험일 상이)",
            exam_start=row["exam_start"], exam_end=row["exam_end"],
            exam_location="대전 철도자격시험장 또는 공단 지정 장소",
        )
        events.append(event)
    return events


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    verified_notice()
    events = make_events()
    report = {
        "source_id": SOURCE_ID,
        "status": "published_and_imported" if args.apply else "verified_not_applied",
        "official_portal": OFFICIAL_PORTAL, "agency_authored_hwp_mirror_notice": MIRROR_NOTICE,
        "agency_authored_hwp_mirror_download": MIRROR_HWP,
        "provenance_note": "TS official licence portal blocked automated access. This is the TS-authored amended 2026 notice copied to a publisher site; the original HWP bytes are preserved. A newer TS per-round notice may change dates or available seats.",
        "hwp_sha256": HWP_SHA256,
        "event_count": len(events),
        "events": [{key: event[key] for key in
                    ("id", "qualification_id", "exam_title", "registration_start", "registration_end", "exam_start", "exam_end")}
                   for event in events],
        "caveat": "These are official exam periods, not the day assigned to each applicant. The stage 7 period began before this collection date but remained open. The HWP says the functional/practical dates can change with pass counts and equipment demand, and results are checked after 18:00 on the individual exam day.",
    }
    if args.apply:
        with sqlite3.connect(DB, timeout=30) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            for name in {row["name"] for row in ROWS}:
                if connection.execute(
                    "SELECT id,name,family FROM qualification WHERE id=?", (f"NP:{name}",)
                ).fetchone() != (f"NP:{name}", name, "national_professional"):
                    raise ValueError(f"Catalog identity changed: {name}")
            for event in events:
                if connection.execute(
                    "SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=? "
                    "AND exam_end=? AND phase=? AND source_id<>? LIMIT 1",
                    (event["qualification_id"], event["exam_start"], event["exam_end"],
                     event["phase"], SOURCE_ID),
                ).fetchone():
                    raise ValueError(f"Another source already supplies {event['id']}")
            with connection:
                upsert_source(connection, {
                    "id": SOURCE_ID,
                    "title": "2026년도 철도종사자 자격시험 시행계획 공고(변경)",
                    "provider": "한국교통안전공단", "source_url": OFFICIAL_PORTAL,
                    "raw_path": str(HWP.relative_to(ROOT)).replace("\\", "/"),
                    "retrieved_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
                    "source_modified_at": "2026-03-30", "sha256": HWP_SHA256,
                    "rows": len(events),
                })
                connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
                connection.executemany(INSERT_EVENT, events)
    AUDIT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
