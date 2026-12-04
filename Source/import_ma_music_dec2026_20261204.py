"""Import the official December 2026 Seoul music practical grade exam.

The timetable is printed in an issuer-hosted JPEG, not HTML text. The JPEG
and its parent notice are pinned by SHA-256 and manually transcribed in the
audit. The notice's official HWP application form explicitly lists all four
instruments, and the issuer's qualification page maps them to registration
numbers. By default this script only validates and writes that audit; database
insertion requires --import. The announced 12/24 notification is the assigned
performance time, *not* the result announcement.

Run: python import_ma_music_dec2026_20261204.py --database COPY.sqlite3 --import
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw" / "nonit_private_gap_batch2_20261204"
NOTICE_HTML = RAW / "piano_dec2026_notice.html"
NOTICE_IMAGE = RAW / "piano_dec2026_1.jpg"
MAP_IMAGE = RAW / "piano_dec2026_2.jpg"
QUALIFICATION_HTML = RAW / "piano_qualification_info.html"
APPLICATION_HWP = RAW / "piano_dec2026_application.hwp"
APPLICATION_HTML = RAW / "piano_dec2026_application.html"
AUDIT = ROOT / "audit_ma_music_dec2026_20261204.json"
SOURCE_ID = "ma-music-grade-2026-dec-seoul"
INSTRUMENTS = {
    "피아노": ("P:2013-1581", "2013-1581"),
    "실용피아노": ("P:2013-2672", "2013-2672"),
    "바이올린": ("P:2013-2671", "2013-2671"),
    "플루트": ("P:2013-2673", "2013-2673"),
}
NOTICE_URL = "http://www.ma.or.kr/bbs/board.php?bo_table=e1&wr_id=19"
NOTICE_IMAGE_URL = "http://www.ma.or.kr/data/editor/2612/52567bb430acaff6872997016c243a4c_1796099251_8446.jpg"
MAP_IMAGE_URL = "http://www.ma.or.kr/data/editor/2612/52567bb430acaff6872997016c243a4c_1796099371_2585.jpg"
QUALIFICATION_URL = "http://www.ma.or.kr/bbs/board.php?bo_table=c1&wr_id=2"
SHA256 = {
    NOTICE_HTML: "2ef9196f1efbacc334d4f95be62389f9d97567f6448964f9a2d0976bd031c061",
    NOTICE_IMAGE: "5ef698fc38adfa4153c63b8db55be7b0649981f0d72062b639839e3182ebe472",
    MAP_IMAGE: "2b670747785c193d7552d4cbef357e5b898f1cd4aa625a70cfcc66ebde2f874a",
    QUALIFICATION_HTML: "e0038cf10538a52f06887e223a2be7eee7cccb32282b7dab96db6a26500adac6",
    APPLICATION_HWP: "1e533477fa9bfcf0d68b8bd9501a60943f52519451d2c7e695e2e02d4f97ff1b",
    APPLICATION_HTML: "1a1f47c946c7f055cf6f04f9d0077bd69827be0dd47b0cdab1dc6321d93549f9",
}
KST = timezone(timedelta(hours=9))


def reviewed_notice() -> dict:
    for path, expected in SHA256.items():
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f"Official source changed: {path.name}; recheck dates visually")
    html = BeautifulSoup(NOTICE_HTML.read_bytes(), "html.parser")
    title = html.find(id="bo_v_title")
    images = [image.get("src") for image in html.select("#bo_v_con img")]
    if not title or "2026년 12월 일반 음악실기급수자격검정(서울)" not in title.get_text(" ", strip=True):
        raise ValueError("Unexpected music exam notice")
    if images != [NOTICE_IMAGE_URL, MAP_IMAGE_URL]:
        raise ValueError("The official music exam images changed")
    application_links = [link.get("href", "") for link in html.select("a[href]")
                         if "download.php" in link.get("href", "")]
    if not any("bo_table=e1" in link and "wr_id=19" in link and "no=0" in link
               for link in application_links):
        raise ValueError("Official application attachment link missing from notice")
    info = BeautifulSoup(QUALIFICATION_HTML.read_bytes(), "html.parser")
    body = info.find(id="bo_v_con")
    if body is None:
        raise ValueError("Official music qualification information missing")
    details = body.get_text(" ", strip=True)
    if "음악실기급수자격" not in details:
        raise ValueError("Official music qualification title not confirmed")
    for instrument, (_, number) in INSTRUMENTS.items():
        if f"{instrument}: {number}" not in details:
            raise ValueError(f"Official {instrument} registration number not confirmed")
    # This HTML was extracted locally from the pinned issuer-hosted HWP with
    # hwp5html --html. Its application form row lists the four instruments.
    application = BeautifulSoup(APPLICATION_HTML.read_bytes(), "html.parser")
    category_rows = [row.get_text(" ", strip=True) for row in application.select("tr")
                     if "응시구분" in row.get_text(" ", strip=True)]
    if len(category_rows) != 1:
        raise ValueError("Official application instrument row missing")
    category = "".join(category_rows[0].split())
    if not all(instrument in category for instrument in INSTRUMENTS):
        raise ValueError("Official application does not list all four instruments")
    if date(2026, 12, 14).weekday() != 0 or date(2026, 12, 18).weekday() != 4:
        raise ValueError("Official registration weekdays disagree with calendar")
    if date(2026, 12, 24).weekday() != 3 or date(2026, 12, 26).weekday() != 5:
        raise ValueError("Official exam/notification weekdays disagree with calendar")
    # Manually transcribed from the pinned first JPEG, checked visually.
    return {
        "registration_start": "2026-12-14",
        "registration_end": "2026-12-18",
        "exam_date": "2026-12-26",
        "performance_time_notification_date": "2026-12-24",
        "result_date": None,
        "exam_location": "서울 성북구 보문로 51 한국학원총연합회관 7층 강당",
        "location_scope": "서울 공고에 한정",
        "qualification_scope": "공고 첨부 응시원서의 응시구분에 피아노, 실용피아노, 바이올린, 플루트가 명시되고, 발급기관 자격정보에 네 등록번호가 명시됨",
        "application_instruments": list(INSTRUMENTS),
    }


def catalog_identities(connection: sqlite3.Connection) -> dict[str, dict]:
    connection.row_factory = sqlite3.Row
    identities = {}
    for instrument, (qualification_id, number) in INSTRUMENTS.items():
        row = connection.execute(
            "SELECT id,name,family,status,managing_body,registration_number "
            "FROM qualification WHERE id=?", (qualification_id,),
        ).fetchone()
        if row is None:
            raise ValueError(f"{instrument} qualification missing")
        identity = dict(row)
        if (identity["name"] != f"음악실기급수자격({instrument})"
                or identity["family"] != "private"
                or identity["status"] != "등록완료"
                or identity["managing_body"] != "(사)한국학원총연합회"
                or identity["registration_number"] != number):
            raise ValueError(f"{instrument} identity changed: {identity}")
        identities[instrument] = identity
    return identities


def build_event(official: dict, instrument: str, identity: dict, source_row: int) -> dict:
    raw = {
        "notice_url": NOTICE_URL,
        "timetable_image_url": NOTICE_IMAGE_URL,
        "qualification_information_url": QUALIFICATION_URL,
        "application_form_notice_url": NOTICE_URL,
        "application_form_raw_sha256": SHA256[APPLICATION_HWP],
        "registration_start": official["registration_start"],
        "registration_end": official["registration_end"],
        "exam_date": official["exam_date"],
        "performance_time_notification_date": official["performance_time_notification_date"],
        "result_date": None,
        "location_scope": official["location_scope"],
        "qualification_scope": official["qualification_scope"],
    }
    event = empty_event(
        f"{SOURCE_ID}:{identity['registration_number']}:2026-12-26", SOURCE_ID, source_row, identity["name"], raw,
    )
    event.update(
        source_record_id=f"e1:19:{identity['registration_number']}:2026-12-26",
        source_record_url=NOTICE_URL,
        qualification_id=identity["id"],
        qualification_type="등록 민간자격",
        exam_title=f"2026년 12월 서울 음악실기급수자격검정 ({instrument})",
        exam_kind="일반급수",
        round_label="2026년 12월 서울",
        phase="practical",
        phase_raw="음악실기",
        schedule_year="2026",
        schedule_year_basis="official_issuer_notice",
        registration_start=official["registration_start"],
        registration_end=official["registration_end"],
        exam_date_raw=official["exam_date"],
        exam_start=official["exam_date"],
        exam_end=official["exam_date"],
        exam_location=official["exam_location"],
        result_date=None,
    )
    return event


def import_events(connection: sqlite3.Connection, events: list[dict]) -> None:
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "2026년 12월 일반 음악실기급수자격검정(서울)",
            "provider": "(사)한국학원총연합회 음악교육협의회",
            "source_url": NOTICE_URL,
            "raw_path": str(NOTICE_IMAGE.relative_to(ROOT)).replace("\\", "/"),
            "retrieved_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
            "source_modified_at": "2026-12-01",
            "sha256": SHA256[NOTICE_IMAGE],
            "rows": len(events),
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        for event in events:
            connection.execute(INSERT_EVENT, event)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    official = reviewed_notice()
    if args.do_import:
        with sqlite3.connect(args.database, timeout=30) as connection:
            identities = catalog_identities(connection)
            events = [build_event(official, instrument, identities[instrument], n)
                      for n, instrument in enumerate(INSTRUMENTS, start=1)]
            import_events(connection, events)
    else:
        with sqlite3.connect(f"file:{args.database}?mode=ro", uri=True) as connection:
            identities = catalog_identities(connection)
            events = [build_event(official, instrument, identities[instrument], n)
                      for n, instrument in enumerate(INSTRUMENTS, start=1)]
    audit = {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "qualification_ids": [identity["id"] for identity in identities.values()],
        "official_notice_url": NOTICE_URL,
        "official_timetable_image_url": NOTICE_IMAGE_URL,
        "official_qualification_information_url": QUALIFICATION_URL,
        "official_application_notice_url": NOTICE_URL,
        "application_attachment_position": "notice attachment no=0; signed download URL may expire",
        "sources": [
            {"url": url, "raw_path": str(path.relative_to(ROOT)).replace("\\", "/"),
             "sha256": SHA256[path]}
            for url, path in (
                (NOTICE_URL, NOTICE_HTML), (NOTICE_IMAGE_URL, NOTICE_IMAGE),
                (MAP_IMAGE_URL, MAP_IMAGE), (QUALIFICATION_URL, QUALIFICATION_HTML),
                (NOTICE_URL, APPLICATION_HWP),
            )
        ],
        "application_extraction": {
            "method": "hwp5html --html --output piano_dec2026_application.html piano_dec2026_application.hwp; parse tr containing 응시구분 with BeautifulSoup; remove whitespace",
            "derived_html_path": str(APPLICATION_HTML.relative_to(ROOT)).replace("\\", "/"),
            "derived_html_sha256": SHA256[APPLICATION_HTML],
            "instruments_in_application": list(INSTRUMENTS),
            "registration_numbers_from_issuer_page": {name: number for name, (_, number) in INSTRUMENTS.items()},
        },
        "reviewed_notice": official,
        "event_ids": [event["id"] for event in events],
        "imported": args.do_import,
        "catalog_writes": len(events) if args.do_import else 0,
        "limitation": "The official notice is for the Seoul exam. No 2027/2028 exam date or result announcement date is published in this notice; 2026-12-24 is only performance time notification.",
    }
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "event_ids": [event["id"] for event in events],
                      "exam_date": events[0]["exam_start"], "result_date": None}, ensure_ascii=False))


if __name__ == "__main__":
    main()
